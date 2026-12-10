import unittest
from datetime import datetime, timezone
import handset_price_replay as h

T=h.stamp('2026-12-10T08:30:00+01:00')
def iso(t):return datetime.fromtimestamp(t/1000,timezone.utc).isoformat()
def q(side='LONG',currency='EUR'):
    return dict(isin='EXAMPLE',productVerified=True,metadata=dict(currency=currency,status=1,underlyingType='SPOT'),
                productModel=dict(isin='EXAMPLE',direction=side,ratio=.1,ko=3000 if side=='LONG' else 5000,
                                  strike=3000 if side=='LONG' else 5000,verifiedSimpleTurbo=True,underlying='XAU/USD',
                                  tradingEndAt=iso(T+36000000)))
def spots(t,g,rate=1):
    return dict(xaus=g,is_genuine_xauusd_spot=True,spot_price_as_of=iso(t),
                usd_eur_meta=dict(rate=rate,fetchedAt=iso(t)),usd_chf_meta=dict(rate=rate,fetchedAt=iso(t)))
def obs(t,b='9,00',a='9,10',exact=False,currency='EUR'):
    return dict(code='PARTIAL',researchOnly=True,observedAt=iso(t),
        sourceTime=iso(t) if exact else None,displayTimePrecision='minute',
        fields={'Anzeigezeit':h.local(t).strftime('%d/%m/%Y %H:%M'),'Geld':b,'Brief':a,
                'Währung':currency,'Handelsplatz':'Example'})
class Replay(unittest.TestCase):
    def setUp(self):
        h._issued.clear();h._market.clear();h._fx.clear();h._gold.clear()
        self.previous={}
    def tick(self,t,s,o=None,quote=None,row=None):
        quote=quote or q()
        r=dict(isin='EXAMPLE',state='issuer-evidence-complete',direction=quote['productModel']['direction'],handsetObservation=o)
        r.update(row or {})
        next_=dict(items=[{'isin':'EXAMPLE'}])
        h.attach(next_,self.previous,[r],{'EXAMPLE':quote},s,t)
        self.previous=next_
        return next_['items'][0]['screenPrice']
    def test_delayed_receipts_two_sides_no_lookahead(self):
        self.tick(T+3000,spots(T+2000,4000))
        o=obs(T+9000)
        p=self.tick(T+45000,spots(T+44000,4005),o)
        self.assertEqual((p['bid'],p['ask']),(9.5,9.6))
        p=self.tick(T+63000,spots(T+62000,4010),o)
        self.assertIsNone(p['comparison'])
        later=obs(T+68000,'10,04','10,17')
        r=self.tick(T+250000,spots(T+249000,4020),later)
        cmp=r['comparison']
        self.assertEqual((cmp['bidErrorCents'],cmp['askErrorCents']),(4,7))
        self.assertEqual((cmp['forecastAt'],cmp['quality']),(T+63000,'approximate-minute'))
        self.assertEqual(r['_samples'],[])
        self.assertFalse(r['executable'])
        self.assertEqual(self.tick(T+255000,spots(T+254000,4020),later)['comparison'],cmp)
    def test_source_clock_holdout_no_approximate_training(self):
        o=obs(T+9000,exact=True)
        self.tick(T+10000,spots(T+8000,4000),o)
        self.tick(T+65000,spots(T+64000,4001),o)
        r=self.tick(T+75000,spots(T+73000,4002),obs(T+70000,'9,20','9,34',True))
        self.assertEqual(r['comparison']['quality'],'source-window')
        self.assertEqual(len(r['_samples']),1)
        rows=[[i,.1,.15,10,11] for i in range(12)]
        self.assertEqual(h.offsets(rows),[.1,.15])
        self.assertEqual(h.offsets(rows[:8]),(0,0))
        self.assertEqual(h.offsets(rows[:8]+[[i,-.1,-.2,10,11] for i in range(4)]),[0,0])
    def test_never_recompute_forecast_after_capture(self):
        self.tick(T+10000,spots(T+8000,4000),obs(T+9000))
        self.tick(T+93000,spots(T+62000,4010),obs(T+9000))
        p=self.tick(T+97000,spots(T+94000,4011),obs(T+68000))
        self.assertIsNone(p['comparison'])
    def test_short_fx(self):
        o=obs(T+9000,currency='CHF')
        self.tick(T+10000,spots(T+8000,4000),o,q('SHORT','CHF'))
        p=self.tick(T+40000,spots(T+39000,3990,1.01),o,q('SHORT','CHF'))
        self.assertEqual((p['bid'],p['ask']),(11.01,11.11))
    def test_clock_currency_delayed_spread(self):
        t=T+12000
        for field,value in [('Anzeigezeit','10/12/2026 08:29'),('Hinweis','Kurse verzögert'),
                            ('Brief','8,00'),('Handelsplatz',''),('Währung','USD')]:
            o=obs(t);o['fields'][field]=value
            self.assertIsNone(h.screen(o,t))
        p=self.tick(t,spots(t-1000,4000),obs(t,currency='CHF'))
        self.assertEqual(p['state'],'waiting-for-aligned-screen')
    def test_no_cross_contract_or_venue(self):
        o=obs(T+9000)
        self.tick(T+10000,spots(T+8000,4000),o)
        self.tick(T+63000,spots(T+62000,4010),o)
        other=obs(T+68000);other['fields']['Handelsplatz']='Other'
        self.assertIsNone(self.tick(T+71000,spots(T+70000,4011),other)['comparison'])
        q2=q();q2['productModel']['ratio']=.2
        p=self.tick(T+80000,spots(T+79000,4050),None,q2)
        self.assertEqual(p['state'],'waiting-for-aligned-screen')
    def test_missing_or_conflicting_current_inputs(self):
        o=obs(T+9000)
        self.tick(T+10000,spots(T+8000,4000),o)
        self.assertEqual(self.tick(T+140000,spots(T,4000),o)['state'],'waiting-for-market')
        self.assertEqual(self.tick(T+145000,{},o,row={'state':'terminated'})['state'],'missing-contract')
        self.assertEqual(self.tick(T+147000,{},o,row={'fieldRecovery':{'unresolvedConflicts':['ko']}})['state'],'missing-contract')
    def test_barrier_latched_and_original_times(self):
        o=obs(T+9000)
        self.tick(T+10000,spots(T+8000,4000),o)
        self.assertEqual(self.tick(T+40000,spots(T+39000,2999),o)['state'],'barrier-or-strike-reached')
        self.assertEqual(self.tick(T+60000,spots(T+59000,4100),o)['state'],'barrier-or-strike-reached')
        s=spots(T+60000,4000);s['usd_eur_meta']['fetchedAt']=iso(T)
        self.assertNotIn('EUR',h.markets(s,T+60000))
    def test_no_history_no_retroactive_morning_anchor(self):
        self.assertEqual(self.tick(T+900000,spots(T+899000,4000),obs(T+9000))['state'],'waiting-for-aligned-screen')
    def test_transient_contract_gap_retains_research_anchor_only(self):
        o=obs(T+9000)
        self.tick(T+10000,spots(T+8000,4000),o)
        q2=q();q2['productVerified']=False
        paused=self.tick(T+30000,spots(T+29000,4001),None,q2)
        self.assertNotIn('bid',paused)
        self.assertEqual(paused['state'],'missing-contract')
        self.assertEqual(self.tick(T+40000,spots(T+39000,4002))['bid'],9.2)
        self.tick(T+50000,spots(T+49000,4003),None,row={'state':'terminated'})
        self.assertEqual(self.tick(T+60000,spots(T+59000,4004))['state'],'waiting-for-aligned-screen')

    def test_cross_cycle_original_pair_and_no_clock_relaxation(self):
        # FX and spot supplied on different cycles. Both originals align
        # with the handset minute; neither clock is rewritten.
        s=spots(T+2000,4000)
        s['xaus']=None
        self.tick(T+3000,s)
        s=spots(T+8000,4000)
        del s['usd_eur_meta']
        self.tick(T+10000,s,obs(T+9000))
        self.assertEqual(self.previous['items'][0]['screenPrice']['state'],'waiting-for-market')
        s=spots(T+25000,4001)
        s['usd_eur_meta']['fetchedAt']=iso(T+25000)
        p=self.tick(T+26000,s,obs(T+9000))
        self.assertEqual(p['state'],'estimated')
        self.assertEqual(p['anchor']['goldAt'],T+8000)
        self.assertEqual(p['anchor']['fxAt'],T+2000)
        self.assertEqual((p['bid'],p['ask']),(9.1,9.2))
        self.assertIsNone(p['comparison'])
        self.assertEqual(self.tick(T+100000,{},obs(T+9000))['state'],'waiting-for-market')

    def test_cross_cycle_keeps_skew_and_current_source_gates(self):
        self.tick(T+3000,spots(T+2000,4000))
        s=spots(T+25000,4001)
        s['usd_eur_meta']['fetchedAt']=iso(T+2000)
        p=self.tick(T+26000,s,obs(T+25000))
        self.assertEqual(p['state'],'waiting-for-market')
        self.assertNotIn('bid',p)
