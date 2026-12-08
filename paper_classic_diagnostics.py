"""Local, passive cycle evidence; never a trade or an account ledger."""
import math
import sqlite3
import subprocess
from urllib.error import HTTPError, URLError

SLOT_MS = 30_000
KEEP_SLOTS = 7 * 24 * 60 * 60 * 1000 // SLOT_MS
CODES = frozenset({'observation-committed', 'duplicate', 'outside-session',
                   'writer-busy', 'permission-denied', 'source-timeout',
                   'source-unavailable', 'spot-unavailable', 'candle-unavailable',
                   'policy-invalid', 'ledger-invalid', 'input-expired',
                   'evaluator-failed', 'unexpected-error', 'unknown-result'})


def result_code(result):
    if not isinstance(result, dict):
        return 'unknown-result'
    return {'booked': 'observation-committed', 'duplicate': 'duplicate',
            'outside-session': 'outside-session'}.get(result.get('status'), 'unknown-result')


def error_code(exc):
    # Classify only known error types/messages. Never persist arbitrary text.
    if isinstance(exc, PermissionError) or (isinstance(exc, HTTPError) and exc.code in (401,403)):
        return 'permission-denied'
    if isinstance(exc, subprocess.TimeoutExpired):
        return 'evaluator-failed'
    if isinstance(exc, TimeoutError) or (isinstance(exc, URLError) and isinstance(exc.reason, TimeoutError)):
        return 'source-timeout'
    if isinstance(exc, (URLError, HTTPError)):
        return 'source-unavailable'
    if isinstance(exc, subprocess.CalledProcessError):
        return 'evaluator-failed'
    if isinstance(exc, sqlite3.Error):
        return 'ledger-invalid'
    if isinstance(exc, (ValueError, RuntimeError)):
        message = str(exc)
        if message == 'both spot sources unavailable':
            return 'spot-unavailable'
        if message in ('stale original spot', 'inputs expired before commit', 'late or closed'):
            return 'input-expired'
        if message == 'original rule not verified':
            return 'policy-invalid'
        if message in ('registered ledger absent; restore required', 'wrong registered ledger'):
            return 'ledger-invalid'
        if message.startswith(('incomplete ', 'insufficient overlapping original ')) and message.endswith((' candles', ' history')):
            return 'candle-unavailable'
    return 'unexpected-error'



PROFILES=('trend800nov','normal1000nov','ema3000nov','noema5000nov',
          'trend1000dec','normal1000dec','early1000dec','early5m1000nov')
CATEGORIES=frozenset(('no_signal','source_gap','product_gap','rule_block','entered','existing_position','other'))
DIRECTIONS=frozenset(('LONG','SHORT','NEUTRAL','unknown'))
RULE_CODES=frozenset(('plan-not-ready','knockout-protection','signal-score-weak','risk-limit',
    'ema-stretch-and-signal-age','ema-stretch','signal-age','two-candle-wait',
    'no-early-warning','crv-obstacle','spot-close-distance'))
PRODUCT_CODES=frozenset(('product-quote-missing','product-not-approved'))


def observed_time(value):
    if type(value) in (int,float) and math.isfinite(value) and 0<value<=1e15 and value==int(value):
        return int(value)
    return None


def profile_observation(profile, now, original_spot_at, market, control, had_position):
    """Redacted observation of the original committed evaluator, not a new decision."""
    if profile not in PROFILES or control.get('checkedAt')!=now:
        return None
    source_at=observed_time(original_spot_at)
    market_at=observed_time(market.get('dataAt'))
    bar_at=observed_time(market.get('analysisBarAt'))
    direction=market.get('direction')
    direction=direction if direction in DIRECTIONS else 'unknown'
    from paper_profit_summary import entry_block_code
    reason=control.get('reason')
    reason=reason if isinstance(reason,str) else ''
    block=entry_block_code(reason)
    fresh=(source_at is not None and market_at==source_at and
           0<=now-source_at<=60_000 and market.get('priceFresh') is True)
    if not had_position and reason=='Neuer Simulationsfall gespeichert' and control.get('activeCase'):
        # A committed entry is a fact, even if its source evidence is suspect.
        # sourceVerified remains separate so no invalid entry becomes approved.
        category='entered'
    elif not fresh or block=='source-not-fresh':
        category='source_gap'
    elif market.get('ready') is not True:
        category='other'
    elif had_position:
        category='existing_position'
    elif block in PRODUCT_CODES:
        category='product_gap'
    elif direction=='NEUTRAL' and (block in ('no-direction','plan-not-ready') or reason.startswith('Einstieg wartet:')):
        category='no_signal'
    elif block in RULE_CODES:
        category='rule_block'
    else:
        category='other'
    return dict(profile=profile,observationAt=now,sourceAt=source_at,marketAt=market_at,
                signalBarAt=bar_at,direction=direction,category=category,sourceVerified=fresh)


def valid_profile_rows(rows, started_ms, ended_ms):
    if not isinstance(rows,list) or len(rows)!=len(PROFILES) or not all(isinstance(x,dict) for x in rows):
        raise ValueError('incomplete diagnostic profiles')
    if any(type(x.get('profile')) is not str or type(x.get('observationAt')) is not int for x in rows) or {x.get('profile') for x in rows}!=set(PROFILES):
        raise ValueError('wrong diagnostic profiles')
    actual={x.get('observationAt') for x in rows}
    if len(actual)!=1:
        raise ValueError('mixed diagnostic observation clocks')
    now=next(iter(actual))
    if type(now) is not int or not started_ms<=now<=ended_ms:
        raise ValueError('invalid diagnostic observation clock')
    for row in rows:
        if set(row)!= {'profile','observationAt','sourceAt','marketAt','signalBarAt','direction','category','sourceVerified'}:
            raise ValueError('invalid profile evidence')
        if type(row['direction']) is not str or type(row['category']) is not str or type(row['sourceVerified']) is not bool or row['direction'] not in DIRECTIONS or row['category'] not in CATEGORIES:
            raise ValueError('invalid diagnostic code')
        for key in ('sourceAt','marketAt','signalBarAt'):
            value=row[key]
            if value is not None and (type(value) is not int or observed_time(value)!=value):
                raise ValueError('invalid source clock')
    return now//SLOT_MS


def record(root, started_ms, ended_ms, code, profile_rows=None):
    """Store at most one observed attempt per start slot, with no inferred gaps.

    An observation-committed receipt can represent a wait, not a purchase.
    A duplicate is not a second evaluated observation. No market timestamp is
    inferred from these local wall-clock measurements. This table never writes
    to ledger.sqlite3 and has no network dependency.
    """
    if code not in CODES or type(started_ms) is not int or type(ended_ms) is not int or not 0 < started_ms <= ended_ms:
        raise ValueError('invalid diagnostic event')
    slot = started_ms // SLOT_MS
    observation_slot=None
    if profile_rows is not None:
        if code!='observation-committed': raise ValueError('profile evidence without commit')
        observation_slot=valid_profile_rows(profile_rows,started_ms,ended_ms)
    db = sqlite3.connect(root / 'cycle-diagnostics.sqlite3', timeout=0.25)
    try:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS cycles(slot INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, ended_ms INTEGER NOT NULL, code TEXT NOT NULL)')
            db.execute('INSERT INTO cycles VALUES(?,?,?,?) ON CONFLICT(slot) DO NOTHING', (slot, started_ms, ended_ms, code))
            if observation_slot is not None:
                db.execute('CREATE TABLE IF NOT EXISTS profile_cycles(observation_slot INTEGER NOT NULL, profile TEXT NOT NULL, observation_at INTEGER NOT NULL, source_at INTEGER, market_at INTEGER, signal_bar_at INTEGER, direction TEXT NOT NULL, category TEXT NOT NULL, source_verified INTEGER NOT NULL, PRIMARY KEY(observation_slot,profile))')
                db.executemany('INSERT INTO profile_cycles VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(observation_slot,profile) DO NOTHING',
                    [(observation_slot,r['profile'],r['observationAt'],r['sourceAt'],r['marketAt'],r['signalBarAt'],r['direction'],r['category'],int(r['sourceVerified'])) for r in profile_rows])
            # Highest observed slot bounds storage even after a wall-clock rollback.
            db.execute('DELETE FROM cycles WHERE slot <= (SELECT MAX(slot) FROM cycles) - ?', (KEEP_SLOTS,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='profile_cycles'").fetchone():
                db.execute('DELETE FROM profile_cycles WHERE observation_slot <= (SELECT MAX(slot) FROM cycles) - ?', (KEEP_SLOTS,))
        last_slot=last_at=None
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='profile_cycles'").fetchone():
            row=db.execute('SELECT observation_slot,MAX(observation_at) FROM profile_cycles '
                'GROUP BY observation_slot HAVING COUNT(*)=? AND COUNT(DISTINCT profile)=? '
                'ORDER BY observation_slot DESC LIMIT 1',(len(PROFILES),len(PROFILES))).fetchone()
            if row: last_slot,last_at=row
        if observation_slot is not None:
            stored=db.execute('SELECT profile,observation_at,source_at,market_at,signal_bar_at,direction,category,source_verified '
                              'FROM profile_cycles WHERE observation_slot=? ORDER BY profile',
                              (observation_slot,)).fetchall()
            expected=sorted((r['profile'],r['observationAt'],r['sourceAt'],r['marketAt'],
                             r['signalBarAt'],r['direction'],r['category'],int(r['sourceVerified']))
                            for r in profile_rows)
            if stored!=expected:
                raise ValueError('profile evidence not stored')
            blocked=sum(x[6] in ('source_gap','product_gap','rule_block','other') for x in stored)
            return dict(receiptStatus='complete',missingReceipts=0,invalidReceipts=0,
                        blockedReceipts=blocked,lastEightSlot=last_slot,lastEightAt=last_at)
        status={'duplicate':'duplicate','writer-busy':'busy'}.get(code,'missing')
        result=dict(receiptStatus=status,missingReceipts=len(PROFILES),invalidReceipts=0,
                    blockedReceipts=0)
        if last_slot is not None: result.update(lastEightSlot=last_slot,lastEightAt=last_at)
        return result
    finally:
        db.close()

