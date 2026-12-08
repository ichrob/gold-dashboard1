"""Single on-device booking service for the four classic repeat paper accounts."""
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

COHORT = 'classic-repeat-20261207'
CAPITAL = {'trend800nov':800, 'normal1000nov':1000, 'ema3000nov':3000, 'noema5000nov':5000}
ROOT = Path.home()/'.local/share/bob-classic-repeat'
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
    for profile in CAPITAL:
        names=profiles.names(profile)
        db.execute(f"CREATE TABLE IF NOT EXISTS {names['bob_paper_control']}(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute(f"CREATE TABLE IF NOT EXISTS {names['bob_paper_cases']}(id TEXT PRIMARY KEY,day TEXT,started_at REAL,closed_at REAL,payload TEXT NOT NULL)")
        db.execute(f"CREATE TABLE IF NOT EXISTS {names['bob_paper_days']}(day TEXT PRIMARY KEY,payload TEXT NOT NULL)")


def account_market(profile,market):
    if profile in profiles._PAPER_CAMPAIGN_GATES:
        return profiles.campaign_paper_market(market,profile)
    if profile=='ema3000nov':
        return profiles.relaxed_paper_market(market)
    v=market.get('paperNoEmaEntry') or {}
    return {**market,'plan':v.get('plan'),'entryPlanState':v.get('entryPlanState') or {},
            'entryTimingGate':v.get('entryTimingGate') or {},'paperEntrySource':'no-ema-distance-paper-v1'}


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
        ledgers={p:profiles.Ledger(conn,p) for p in CAPITAL}
        trades={}
        before={}
        for p,ledger in ledgers.items():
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
        for p,ledger in ledgers.items():
            market=analysis['monitoring'][p] if p in trades else account_market(p,analysis['market'])
            policy=dict(profiles.POLICIES[p],campaign_end=before[p]['endAt'],start_at=before[p]['startAt'],campaign_id=COHORT)
            simulation.run_once(ledger,observation['bundle'],market,analysis['selection'],observation['quotes'],now,policy)
            ctl=ledger.execute('SELECT payload FROM bob_paper_control WHERE id=1').fetchone()[0]
            if p not in trades and ctl.get('activeCase'):
                case=ledger.execute('SELECT payload FROM bob_paper_cases WHERE id=%s',(ctl['activeCase'],)).fetchone()[0]
                reconcile_entry(before[p]['cash'],ctl,case,observation['quotes'][case['product']['isin']])
            outcome[p]=dict(cash=ctl['cash'],equity=ctl['equity'],costs=ctl.get('costsDebitedEur',0),active=ctl.get('activeCase'))
        end=current_ms()
        if not now<=end<analysis['learningPolicy']['expiresAt'] or not 0<=end-stamp<=60000:
            raise ValueError('inputs expired before commit')
        db.execute('INSERT INTO receipts VALUES(?,?,?)',(slot,digest,encoded(outcome)))
        db.commit()
        # Separate local research after the authoritative paper transaction.
        # Its state and receipt commit atomically in the research database.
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
        return {'status':'booked','accounts':outcome}
    finally:
        db.close()
