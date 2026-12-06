"""Offline rehearsal of the four original classic account transitions; no market or broker calls."""
import base64
import gzip
import hashlib
import json
import sys
import sqlite3
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import paper_portfolios as portfolios
import paper_simulation as sim

CAPITAL = {'trend800nov': 800, 'normal1000nov': 1000, 'ema3000nov': 3000, 'noema5000nov': 5000}
CLOCK = int(datetime(2026, 12, 7, 10, tzinfo=ZoneInfo('Europe/Zurich')).timestamp()*1000)
ISIN = 'TEST-PAPER-ONLY'
VERSION = 'classic-repeat-rehearsal-v1'


class LocalLedger:
    """Exercise original SQL against three private SQLite tables, only translating dialect."""
    def __init__(self, before):
        self.db = sqlite3.connect(':memory:')
        self.db.create_function('to_timestamp', 1, lambda epoch: epoch)
        self.db.executescript("""
            CREATE TABLE bob_paper_control(id INTEGER PRIMARY KEY,payload TEXT NOT NULL);
            CREATE TABLE bob_paper_cases(id TEXT PRIMARY KEY,day TEXT,started_at REAL,closed_at REAL,payload TEXT NOT NULL);
            CREATE TABLE bob_paper_days(day TEXT PRIMARY KEY,payload TEXT NOT NULL);
        """)
        self.db.execute('INSERT INTO bob_paper_control VALUES(1,?)',(json.dumps(before['control']),))
        for row in before['cases']:
            self.db.execute('INSERT INTO bob_paper_cases VALUES(?,?,?,?,?)',(*row[:-1],json.dumps(row[-1])))
        for day, payload in before['days']:
            self.db.execute('INSERT INTO bob_paper_days VALUES(?,?)',(day,json.dumps(payload)))

    def execute(self,sql,params=()):
        def decode(cursor,row):
            return tuple(json.loads(v) if col[0]=='payload' else v for col,v in zip(cursor.description,row))
        self.db.row_factory=decode
        return self.db.execute(sql.replace(' FOR UPDATE','').replace('::jsonb','').replace('%s','?'),params)

    def snapshot(self):
        return dict(control=self.execute('SELECT payload FROM bob_paper_control').fetchone()[0],
                    cases=self.execute('SELECT id,day,started_at,closed_at,payload FROM bob_paper_cases ORDER BY id').fetchall(),
                    days=self.execute('SELECT day,payload FROM bob_paper_days ORDER BY day').fetchall())


def seed(profile):
    capital=CAPITAL[profile]
    return dict(control=dict(version='paper-four-v1',portfolio=profile,startAt=CLOCK-60000,
        enabled=True,status='scheduled',initialCapital=capital,cash=capital,equity=capital,
        dayOpeningEquity=capital,dayProfit=0,totalProfit=0,realizedProfit=0,currency='EUR'),
        cases=[],days=[])


def observation(stage):
    now=CLOCK+(30000 if stage=='exit' else 0)
    price=3979. if stage=='exit' else 4000.
    plan=dict(kind='candidate',direction='LONG',entry=4000.,stop=3980.,target=4040.,unit='USD/oz')
    market=dict(plan=plan,price=price,dataAt=now,priceFresh=True,ready=True,ruleVersion=VERSION,
        direction='LONG',score=82,analysisBarAt=CLOCK-900000,atr=5,session={'entryAllowed':True},
        trendContext=dict(available=True,intact=True,direction='LONG'),paperCampaignEntries={})
    for p,(source,distance) in portfolios._PAPER_CAMPAIGN_GATES.items():
        market['paperCampaignEntries'][p]=dict(version='campaign-entry-v1',paperOnly=True,
            profile=p,source=source,plan=dict(plan,source=source,experimental=True),
            gate=dict(paperOnly=True,paperProfile=p,spotDistance=distance,maxSignalMinutes=30,maxDeviationAtr=1.5,allowed=True))
    market['relaxedPaper']=dict(version='ema25-paper-v1',paperOnly=True,
        gate=dict(paperOnly=True,maxDeviationAtr=2.5,allowed=True),plan=dict(plan,experimental=True,source='ema25-paper-v1'))
    market['paperNoEmaEntry']=dict(plan=plan,entryTimingGate={'allowed':True},entryPlanState={'state':'ready'})
    choice=dict(isin=ISIN,direction='LONG',scope='XAU/USD',koGuardRequired=True)
    bid,ask=(9.50,9.60) if stage=='exit' else (9.90,10.00)
    q=dict(isin=ISIN,direction='LONG',found=True,marketOpen=True,currency='EUR',source='rehearsal-only',
        bid=bid,ask=ask,bidAt=now,askAt=now,quoteAt=now,productVerified=True,
        metadata=dict(underlyingType='SPOT',underlying='XAU/USD',status=1),
        conditions=dict(ko=dict(value=3000,dateText='07.12.2026',conditionVerified=True,source='synthetic-only')))
    return now,market,{'choices':[choice]},{ISIN:q}


def inputs(profile,stage,scenario=None):
    now,market,selection,quotes=observation(stage)
    bundle=dict(spots=dict(xaus=market['price'],spot_price_as_of=now,xaus_is_spot=True,is_genuine_xauusd_spot=True))
    if scenario is not None:
        original=scenario[stage]
        now,market,selection,quotes,bundle=(original[k] for k in ('now','market','selection','quotes','bundle'))
    # Mirror the per-profile dispatch in run_all. Monitoring consumes an active-trade market.
    if stage!='exit':
        if profile in portfolios._PAPER_CAMPAIGN_GATES:
            market=portfolios.campaign_paper_market(market,profile)
        elif profile=='ema3000nov':
            market=portfolios.relaxed_paper_market(market)
        else:
            variant=market['paperNoEmaEntry']
            market=dict(market,**variant,paperEntrySource='no-ema-distance-paper-v1')
    policy=dict(portfolios.POLICIES[profile],campaign_end=CLOCK+86400000,campaign_id=VERSION)
    return bundle,market,selection,quotes,now,policy


def tick(profile,before,stage,scenario=None):
    ledger=LocalLedger(before)
    try:
        with ledger.db:
            sim.run_once(ledger,*inputs(profile,stage,scenario))
        return ledger.snapshot()
    finally:
        ledger.db.close()


def reconcile(profile,after,stage):
    capital=Decimal(CAPITAL[profile])
    qty=int((capital*Decimal('.65')-3)//Decimal('10.005'))
    start_cost=1+qty*Decimal('10')*Decimal('.0005')
    end_cost=start_cost+1+qty*Decimal('9.50')*Decimal('.0005')
    cash=capital-qty*10-start_cost
    equity=cash+qty*Decimal('9.90')
    if stage=='exit':
        cash=equity=capital-qty*Decimal('.50')-end_cost
    control=after['control']
    assert len(after['cases'])==1, (profile,control.get('reason'))
    case=after['cases'][0][-1]
    fields={'cash':cash,'equity':equity,'realizedProfit':cash-capital if stage=='exit' else -start_cost,
            'costsDebitedEur':end_cost if stage=='exit' else start_cost,'totalProfit':equity-capital}
    for key,expected in fields.items():
        assert abs(Decimal(str(control[key]))-expected)<Decimal('.00000001'), (profile,key,control[key],expected)
    assert case['quantity']==qty and case['ledgerFeesEur']==(2 if stage=='exit' else 1)
    assert case['entryChecklist']['decision']=='entry' and not case['entryChecklist']['requiredFailures']
    assert case['entryQuote']['ask']==10 and case['profile']==profile
    assert case['status']==('closed' if stage=='exit' else 'open')
    if stage=='exit':
        assert case['exitReason']=='stop' and case['cashReleased']==qty*9.5 and case['pendingUnits']==0
        assert control['openUnits']==0 and control['activeCase'] is None
        assert after['days'][0][-1]['closed']==1
    else:
        assert case['remainingUnits']==qty and control['activeCase']==case['id']
    return dict(profile=profile,quantity=qty,cash=str(cash),equity=str(equity),costs=str(fields['costsDebitedEur']))


def packet(step, prior=None, scenario=None):
    if step not in (0,1,2) or (step==0)!=(prior is None):
        raise ValueError('invalid rehearsal sequence')
    parent='0'*64
    if prior is not None:
        raw=gzip.decompress(base64.b64decode(prior['gz_base64'],validate=True))
        parent=hashlib.sha256(raw).hexdigest()
        if parent!=prior['digest'] or prior['step']!=step-1:
            raise ValueError('invalid predecessor')
        previous=json.loads(raw)
        if previous['step']!=step-1 or previous['version']!=VERSION or set(previous['states'])!=set(CAPITAL):
            raise ValueError('wrong input')
    states,summary={},[]
    for profile in CAPITAL:
        if step==0:
            states[profile]=seed(profile)
        else:
            stage=('entry','exit')[step-1]
            states[profile]=tick(profile,previous['states'][profile],stage,scenario)
            summary.append(reconcile(profile,states[profile],stage))
    raw=json.dumps(dict(version=VERSION,synthetic=True,step=step,states=states),
                   sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    return dict(step=step,parent=parent,digest=hashlib.sha256(raw).hexdigest(),
                gz_base64=base64.b64encode(gzip.compress(raw,mtime=0)).decode(),summary=summary)


if __name__=='__main__':
    step=int(sys.argv[1])
    scenario=None
    if len(sys.argv)>2:
        with open(sys.argv[2]) as fixture:
            scenario=json.load(fixture)
    print(json.dumps(packet(step,json.load(sys.stdin) if step else None,scenario)))
