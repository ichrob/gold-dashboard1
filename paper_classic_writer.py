"""Single on-device booking service for four repeats and four continuations."""
import hashlib
import json
import os
import sqlite3
import subprocess
import time
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import paper_portfolios as profiles
import paper_simulation as simulation
import paper_classic_accounts as accounts

COHORT = 'classic-repeat-20261207'
CAPITAL = {'trend800nov':800, 'normal1000nov':1000, 'ema3000nov':3000, 'noema5000nov':5000}
ACTIVE_PROFILES = accounts.ACTIVE_PROFILES
ROOT = Path(os.environ.get('BOB_CLASSIC_ROOT', Path.home()/'.local/share/bob-classic-repeat'))
ZONE = ZoneInfo('Europe/Zurich')
EARLIEST = int(datetime(2026,12,7,8,tzinfo=ZONE).timestamp()*1000)
# Exchange holiday calendar for the December 2026 cohort.
CLOSED = {'2026-12-24','2026-12-25','2026-12-31','2027-01-01'}


def trading_date(day):
    return day.weekday()<5 and day.isoformat() not in CLOSED


def study_end(now):
    day=datetime.fromtimestamp(now/1000,ZONE).date()
    remaining=19
    while remaining:
        day+=timedelta(days=1)
        remaining-=int(trading_date(day))
    return int(datetime(day.year,day.month,day.day,16,tzinfo=ZONE).timestamp()*1000)


def encoded(obj):
    return json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False)


class Adapter:
    def __init__(self, db):
        self.db=db

    def execute(self,sql,params=()):
        cur=self.db.cursor()
        cur.row_factory=lambda c,row: tuple(json.loads(v) if k[0]=='payload' else v for k,v in zip(c.description,row))
        return cur.execute(sql.replace(' FOR UPDATE','').replace('::jsonb','').replace('%s','?'),params)


def initialize(db):
    db.execute('CREATE TABLE IF NOT EXISTS receipts(slot INTEGER PRIMARY KEY, input_sha TEXT NOT NULL, result TEXT NOT NULL)')
    for profile in ACTIVE_PROFILES:
        names=profiles.names(profile)
        db.execute(f"CREATE TABLE IF NOT EXISTS {names['bob_paper_control']}(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute(f"CREATE TABLE IF NOT EXISTS {names['bob_paper_cases']}(id TEXT PRIMARY KEY,day TEXT,started_at REAL,closed_at REAL,payload TEXT NOT NULL)")
        db.execute(f"CREATE TABLE IF NOT EXISTS {names['bob_paper_days']}(day TEXT PRIMARY KEY,payload TEXT NOT NULL)")


def account_market(profile,market,now=None):
    now=market.get('dataAt') if now is None else now
    if profile in profiles._PAPER_CAMPAIGN_GATES:
        return profiles.campaign_paper_market(market,profile)
    if profile=='ema3000nov':
        return profiles.relaxed_paper_market(market)
    if profile=='noema5000nov':
        v=market.get('paperNoEmaEntry') or {}
        return {**market,'plan':v.get('plan'),'entryPlanState':v.get('entryPlanState') or {},
                'entryTimingGate':v.get('entryTimingGate') or {},'paperEntrySource':'no-ema-distance-paper-v1'}
    if profile=='early1000dec':
        return profiles.warning_paper_market(market,now)
    if profile=='early5m1000nov':
        return profiles.two_candle_paper_market(market,now)
    # trend1000dec and normal1000dec retain their original main-market policy.
    return market


def profile_policy(profile, control):
    policy=dict(profiles.POLICIES[profile],campaign_end=control['endAt'],start_at=control['startAt'])
    if profile in CAPITAL: policy['campaign_id']=COHORT
    return policy


def profile_selections(observation, markets):
    request=dict(now=observation['now'],bundle=observation['bundle'],products=observation['products'],
                 quotes=observation['quotes'],markets=markets)
    output=subprocess.run(['node',str(Path(__file__).parent/'ops/classic-repeat/select-profiles.cjs')],
        input=encoded(request),text=True,capture_output=True,timeout=20,check=True).stdout
    selected=json.loads(output)
    if set(selected)!=set(markets): raise ValueError('incomplete profile selections')
    return selected


def decimal(value):
    return Decimal(str(value))


def reconcile_entry(cash,control,case,q):
    quantity=case['quantity']
    ask=decimal(q['ask'])
    paid=ask*quantity
    costs=1+paid*Decimal('.0005')
    expected=decimal(cash)-paid-costs
    for actual,target in [(control['cash'],expected),(control['equity'],expected+quantity*decimal(q['bid'])),
                          (case['ledgerCostsDebited'],costs),(case['allocated'],paid)]:
        if abs(decimal(actual)-target)>Decimal('.0000001'):
            raise ValueError('independent entry balance mismatch')
    if quantity<=0 or int(quantity)!=quantity or case['ledgerFeesEur']!=1:
        raise ValueError('entry quantities or fees')


def _research_receipt(path, slot, digest, state, observed_at, outcome):
    import early_warning_external_review as review
    return review.record_receipt(Path(path).parent/'early-warning-review-v1.sqlite3',
                                 slot, digest, state, observed_at, outcome)


def book(path, observation, proof, current_ms):
    now=observation['now']
    if type(now) is not int or now<EARLIEST:
        raise ValueError('outside cohort')
    spot=observation['bundle']['spots']
    stamp=int(datetime.fromisoformat(spot['spot_price_as_of'].replace('Z','+00:00')).timestamp()*1000)
    if spot.get('is_genuine_xauusd_spot') is not True or not 0<=now-stamp<=60000:
        raise ValueError('stale original spot')
    slot=now//30000
    digest=hashlib.sha256(encoded(observation).encode()).hexdigest()
    db=sqlite3.connect(path,timeout=45,isolation_level=None)
    review_enabled = os.environ.get("BOB_EARLY_WARNING_REVIEW") == "1" and not (
        os.environ.get("RENDER") or os.environ.get("RENDER_SERVICE_ID"))
    try:
        db.create_function('to_timestamp',1,lambda x:x)
        db.execute('BEGIN IMMEDIATE')
        initialize(db)
        previous=db.execute('SELECT slot,input_sha,result FROM receipts ORDER BY slot DESC LIMIT 1').fetchone()
        if previous and slot<=previous[0]:
            prior=db.execute('SELECT input_sha,result FROM receipts WHERE slot=?',(slot,)).fetchone()
            if prior and prior[0]==digest:
                if review_enabled:
                    _research_receipt(path, slot, digest, 'skipped', current_ms(), 'duplicate')
                return {'status':'duplicate','accounts':json.loads(prior[1])}
            raise ValueError('conflicting or out-of-order event')
        if not 0<=current_ms()-now<=60000 or not trading_date(datetime.fromtimestamp(now/1000,ZONE).date()):
            raise ValueError('late or closed')
        if simulation.background_push.degiro_session(now)!='trading':
            raise ValueError('outside session')
        conn=Adapter(db)
        accounts.assert_ready(db)
        ledgers={p:profiles.Ledger(conn,p) for p in ACTIVE_PROFILES}
        trades={}
        before={}
        for p,ledger in ledgers.items():
            if p in CAPITAL:
                start=dict(version='paper-four-v1',portfolio=p,startAt=now,enabled=True,status='scheduled',
                           initialCapital=CAPITAL[p],cash=CAPITAL[p],equity=CAPITAL[p],currency='EUR',
                           dayOpeningEquity=CAPITAL[p],dayProfit=0,totalProfit=0,realizedProfit=0,
                           endAt=study_end(now),campaign=COHORT)
                ledger.execute('INSERT INTO bob_paper_control VALUES(1,%s) ON CONFLICT DO NOTHING',(encoded(start),))
            before[p]=ledger.execute('SELECT payload FROM bob_paper_control WHERE id=1').fetchone()[0]
            active=ledger.execute('SELECT payload FROM bob_paper_cases WHERE closed_at IS NULL LIMIT 1').fetchone()
            if active: trades[p]=active[0]['engine']['trade']
        args={**observation,'trades':trades,'proof':proof,'earlyWarningReview':review_enabled}
        analysis=json.loads(subprocess.run(['node',str(Path(__file__).parent/'ops/classic-repeat/analyze.cjs')],
                input=encoded(args),text=True,capture_output=True,timeout=40,check=True).stdout)
        outcome={}
        diagnostic_inputs={}
        markets={p:(analysis['monitoring'][p] if p in trades else account_market(p,analysis['market'],now)) for p in ledgers}
        selections=profile_selections(observation,{p:m for p,m in markets.items() if p not in trades})
        for p,ledger in ledgers.items():
            market=markets[p]
            policy=profile_policy(p,before[p])
            selection=analysis['selection'] if p in trades else selections[p]
            simulation.run_once(ledger,observation['bundle'],market,selection,observation['quotes'],now,policy)
            ctl=ledger.execute('SELECT payload FROM bob_paper_control WHERE id=1').fetchone()[0]
            if p not in trades and ctl.get('activeCase'):
                case=ledger.execute('SELECT payload FROM bob_paper_cases WHERE id=%s',(ctl['activeCase'],)).fetchone()[0]
                reconcile_entry(before[p]['cash'],ctl,case,observation['quotes'][case['product']['isin']])
            outcome[p]=dict(cash=ctl['cash'],equity=ctl['equity'],costs=ctl.get('costsDebitedEur',0),active=ctl.get('activeCase'))
            diagnostic_inputs[p]=(market,ctl,p in trades)
        end=current_ms()
        if not now<=end<analysis['learningPolicy']['expiresAt'] or not 0<=end-stamp<=60000:
            raise ValueError('inputs expired before commit')
        db.execute('INSERT INTO receipts VALUES(?,?,?)',(slot,digest,encoded(outcome)))
        db.commit()
        result={'status':'booked','accounts':outcome}
        # Diagnostics are generated only after the unchanged ledger COMMIT.
        # A diagnostic failure must not change a financial receipt or retry it.
        try:
            import paper_classic_diagnostics as diagnostics
            rows=[diagnostics.profile_observation(p,now,stamp,*diagnostic_inputs[p]) for p in ACTIVE_PROFILES]
            if all(row is not None for row in rows):result['profileEvidence']=rows
        except Exception:
            pass
        # The six-arm review is a separate, opt-in research transaction. Its
        # receipt can fail without changing or replaying the eight-account
        # authoritative commit above.
        if review_enabled:
            try:
                import early_warning_external_review as review
                review.tick(Path(path).parent/'early-warning-review-v1.sqlite3',
                            observation['bundle'], analysis.get('reviewMarket') or analysis['market'],
                            {'confirmed': analysis['selection'],
                             'warning': analysis.get('warningSelection') or {}},
                            observation['quotes'], now,
                            receipt={'slot':slot,'inputSha':digest,'observedAt':end})
            except Exception as exc:
                import sys
                _research_receipt(path, slot, digest, 'failed', current_ms(), type(exc).__name__)
                print('early-warning-review: '+type(exc).__name__, file=sys.stderr)
        return result
    finally:
        db.close()

