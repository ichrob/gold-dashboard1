"""Plan a single eight-account paper slot for the private Cloudflare ledger.

Only the open position and the affected Zurich days are needed. Input and
output are JSON data. There is no broker, network call or durable write here.
"""
import hashlib
import json
import re
import sqlite3
from datetime import datetime

import paper_classic_writer as original

CAMPAIGN = 'classic-cloudflare-20261209'
CAPITAL = dict.fromkeys(original.ACTIVE_PROFILES, 1000) | original.CAPITAL


def used_quote_expiry(quotes, isin, now):
    """Keep the original accepted product/FX clocks valid through commit.

    The original model decides whether a provider pair is usable, including
    its existing paper-only backup and CHF conversion rules. A missing pair
    remains missing; it does not prevent an honest unvalued position update.
    This only bounds how long a plan using an accepted pair may be committed.
    """
    quote = original.simulation.fresh_quote(quotes.get(isin), now, isin)
    if quote is None:
        return None
    clocks = [original.simulation.stamp(quote.get(key) or quote.get('quoteAt'))
              for key in ('bidAt', 'askAt')]
    fx = quote.get('paperFxConversion')
    if fx is not None:
        clocks.append(original.simulation.stamp(fx.get('at')))
    if any(at is None or not 0 <= now-at <= 90000 for at in clocks):
        raise ValueError('accepted product clock missing')
    # The original maximum age is inclusive. Commit clocks are integer ms.
    return int(min(clocks) + 90000) + 1


def plan_slot(snapshot, observation_json):
    # Hash the caller's exact bytes, independent of Python/JS number formatting.
    if not isinstance(observation_json,str) or hashlib.sha256(observation_json.encode()).hexdigest() != snapshot['inputSha']:
        raise ValueError('observation digest mismatch')
    packet = json.loads(observation_json)
    sample,selections,quotes = (packet[k] for k in ('sample','selections','quotes'))
    now = sample['now']
    if type(now) is not int or snapshot['campaign'] != CAMPAIGN or snapshot['slot'] != now // 30000:
        raise ValueError('slot identity')
    day = datetime.fromtimestamp(now/1000, original.ZONE).date()
    if not original.trading_date(day) or original.simulation.background_push.degiro_session(now) != 'trading':
        raise ValueError('outside session')
    day = day.isoformat()
    profiles = set(original.ACTIVE_PROFILES)
    if set(snapshot['accounts']) != profiles or set(selections) != profiles:
        raise ValueError('incomplete accounts')
    monitors = sample['monitoring']
    if set(monitors) != {p for p,row in snapshot['accounts'].items() if row['case'] is not None}:
        raise ValueError('monitoring mismatch')
    spots = sample['spots']
    stamp = original.simulation.stamp(spots['spot_price_as_of'])
    policy = sample['classicPolicy']
    if (spots.get('is_genuine_xauusd_spot') is not True or not original.simulation.finite(spots.get('xaus'))
            or stamp is None or not 0 <= now-stamp <= 60000 or sample.get('classicInputStatus') != 'policy-confirmed'
            or policy.get('sourceDigest') != '2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b'
            or policy.get('version') != 'entry-filter-v2-guarded:baseline'
            or not policy['issuedAt'] <= now < policy['expiresAt']):
        raise ValueError('unverified observation')
    for market in (sample['classicMarket'], *monitors.values()):
        if (market.get('priceFresh') is not True or market.get('price') != spots['xaus']
                or market.get('dataAt') != stamp or market.get('learningPolicy') != policy['version']
                or type(market.get('analysisBarAt')) is not int or not 0 <= now-market['analysisBarAt'] <= 1200000):
            raise ValueError('different observation')
    frames = {'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240}
    if set(sample['windows']) != set(frames):
        raise ValueError('incomplete market windows')
    for tf,minutes in frames.items():
        revision=sample['windows'][tf]
        step=minutes*60000
        if (not 200 <= revision['count'] <= 240 or revision['last'] != (now//step-1)*step
                or type(revision.get('revision')) is not int or revision['revision'] < 1
                or not re.fullmatch(r'[a-f0-9]{64}', revision['digest'])):
            raise ValueError('missing closed original window')
    bars=list(map(json.loads,sample['stopBars']))
    if len(bars)!=20 or bars[-1]['openTime']!=sample['windows']['5m']['last']:
        raise ValueError('incomplete stop study input')
    bundle = {'spots':spots, 'history':{'bars_by_tf':{'5m':bars}}}
    result = {}
    quote_expiries = {}
    db = sqlite3.connect(':memory:')
    try:
        db.executescript("""
            CREATE TABLE bob_paper_control(id INTEGER PRIMARY KEY,payload TEXT NOT NULL);
            CREATE TABLE bob_paper_cases(id TEXT PRIMARY KEY,day TEXT,started_at REAL,closed_at REAL,payload TEXT NOT NULL);
            CREATE TABLE bob_paper_days(day TEXT PRIMARY KEY,payload TEXT NOT NULL);
        """)
        db.create_function('to_timestamp', 1, lambda value:value)
        ledger = original.Adapter(db)
        for p in original.ACTIVE_PROFILES:
            before = snapshot['accounts'][p]
            ctl, case, days = before['control'], before['case'], before['days']
            db.execute('SAVEPOINT account')
            if (ctl['portfolio'] != p or ctl['campaign'] != CAMPAIGN or ctl['currency'] != 'EUR'
                    or ctl['initialCapital'] != CAPITAL[p] or ctl['startAt'] != snapshot['startAt']
                    or not ctl['startAt'] <= now or ctl['endAt'] <= ctl['startAt']):
                raise ValueError('account identity')
            ledger.execute('INSERT INTO bob_paper_control VALUES(1,%s)', (original.encoded(ctl),))
            occupied = before.get('occupied')
            if occupied is not None:
                if case is not None or not re.fullmatch(r'[a-f0-9]{64}',occupied):
                    raise ValueError('unexpected archived identity')
                # Presence only. The original INSERT ... ON CONFLICT must see
                # this archived key. No archived payload is transferred or read.
                ledger.execute("INSERT INTO bob_paper_cases(id,closed_at,payload) VALUES(%s,1,'{}')",(occupied,))
            if ctl['activeCase'] != (case['id'] if case is not None else None):
                raise ValueError('position identity')
            if case is not None:
                if (case['payload']['id'] != case['id'] or case['day'] != case['payload']['day']
                        or case['payload']['profile'] != p or case['payload'].get('campaign') != CAMPAIGN):
                    raise ValueError('position provenance')
                ledger.execute('INSERT INTO bob_paper_cases VALUES(%s,%s,%s,NULL,%s)',
                               (case['id'],case['day'],case['started_at'],original.encoded(case['payload'])))
            if set(days) != ({day,case['day']} if case else {day}):
                raise ValueError('incomplete day state')
            for key,value in days.items():
                if value is not None:
                    ledger.execute('INSERT INTO bob_paper_days VALUES(%s,%s)', (key,original.encoded(value)))
            market = monitors[p] if case else original.account_market(p,sample['classicMarket'],now)
            rules = dict(original.profile_policy(p,ctl), campaign_id=CAMPAIGN)
            original.simulation.run_once(ledger,bundle,market,selections[p],quotes,now,rules)
            after = ledger.execute('SELECT payload FROM bob_paper_control WHERE id=1').fetchone()[0]
            cases = ledger.execute('SELECT id,day,started_at,closed_at,payload FROM bob_paper_cases WHERE id IS NOT %s',(occupied,)).fetchall()
            if len(cases) > 1 or (case and not cases):
                raise ValueError('unexpected case transition')
            newcase = None
            if cases:
                key,case_day,started,closed,payload = cases[0]
                newcase = dict(id=key,day=case_day,started_at=started,closed_at=closed,payload=payload)
                isin = payload['product']['isin']
                if not case:
                    # The original booking engine may accept a verified paper
                    # backup or dated CHF pair. Reconcile its accepted EUR pair,
                    # never missing/stale native fields on the provider envelope.
                    accepted = original.simulation.fresh_quote(quotes.get(isin),now,isin)
                    if accepted is None:
                        raise ValueError('new case without accepted original quote')
                    original.reconcile_entry(ctl['cash'],after,payload,accepted)
                if isin not in quote_expiries:
                    quote_expiries[isin] = used_quote_expiry(quotes, isin, now)
            stored = dict(ledger.execute('SELECT day,payload FROM bob_paper_days').fetchall())
            if stored.keys()-days.keys():
                raise ValueError('unexpected model day')
            changed = {k:v for k,v in stored.items() if days[k] != v}
            result[p] = {'control':after,'case':newcase,'days':changed}
            # Temporary SQLite only. No rows from a previous profile can leak.
            db.execute('ROLLBACK TO account')
            db.execute('RELEASE account')
    finally:
        db.close()
    deadlines = [at for at in quote_expiries.values() if at is not None]
    plan = dict(campaign=CAMPAIGN,slot=snapshot['slot'],previousSlot=snapshot['previousSlot'],
                inputSha=snapshot['inputSha'],accounts=result,
                quoteExpiresAt=min(deadlines) if deadlines else None)
    if 'earlyWarningReview' in snapshot:
        # Research never changes an account plan or retries a financial slot.
        try:
            from paper_classic_warning_review import plan_review
            plan['earlyWarningReview'] = plan_review(snapshot['earlyWarningReview'], bundle,
                sample['classicMarket'], selections, quotes, now, used_quote_expiry)
        except Exception as exc:
            plan['earlyWarningReview'] = dict(state='failed', outcome=type(exc).__name__)
    return plan
