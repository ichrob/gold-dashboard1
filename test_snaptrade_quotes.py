import copy
from decimal import Decimal
from datetime import datetime,timezone,timedelta
from pathlib import Path
import unittest
from unittest.mock import patch
import snaptrade_quotes as q
import snaptrade_bridge as b
from test_product_quotes import snapshot,ISIN,NOW

SG_ISIN='DE000FG7N6Z2'


class HoldingQuotesTests(unittest.TestCase):
    def test_bnp_factor_observation_without_gold_gate_or_approval(self):
        data=snapshot();data['result']['productName']='Synthetic Faktor Long';data['result']['first']['underlyingISIN']='SYNTHETIC'
        out=q.parse_bnp(data,ISIN,'EUR',NOW)
        self.assertTrue(out['current']);self.assertFalse(out['tradeApproved']);self.assertFalse(out['isDegiroQuote'])
        self.assertEqual(out['bidAt'],'2026-09-30T16:06:00.282000+00:00')
        stale=q.freshness(out,NOW+timedelta(seconds=100))
        self.assertFalse(stale['current'])

    def test_no_implicit_sg_time_no_future_no_crossed_pair(self):
        product=dict(Isin=SG_ISIN,Id=1,Currency='EUR',ExchangeCode='CBDE',Status=129,ProductClassificationId=44100,TodayBarrierHitDate='2026-01-01T12:00:00Z')
        point=dict(Bid=10,Ask=11,Date=NOW.isoformat())
        result=q.parse_sg(product,[point],SG_ISIN,'EUR',NOW)
        self.assertTrue(result['current']);self.assertFalse(result['ended'])
        self.assertEqual(result['kind'],'issuer-chart')
        for change in ({'Date':'2026-09-30T16:06:00'},{'Ask':9},{'Bid':float('nan')}):
            with self.assertRaises(ValueError):q.parse_sg(product,[dict(point,**change)],SG_ISIN,'EUR',NOW)
        future=q.parse_sg(product,[dict(point,Date=(NOW+timedelta(seconds=1)).isoformat())],SG_ISIN,'EUR',NOW)
        self.assertFalse(future['current'])
        self.assertFalse(q.parse_sg(product,[],SG_ISIN,'EUR',NOW)['current'])


    def test_sg_earlier_bid_only_does_not_discard_later_original_pair(self):
        product=dict(Isin=SG_ISIN,Id=1,Currency='EUR',ExchangeCode='CBDE',Status=129,ProductClassificationId=44100)
        first=dict(Bid=10,Ask=0,Date=(NOW-timedelta(seconds=30)).isoformat())
        last=dict(Bid=11,Ask=12,Date=NOW.isoformat())
        out=q.parse_sg(product,[first,last],SG_ISIN,'EUR',NOW)
        self.assertTrue(out['current'])
        self.assertEqual((out['bid'],out['ask']),('11','12'))
        self.assertEqual(out['bidAt'],NOW.isoformat())
        self.assertEqual(out['askAt'],NOW.isoformat())
        self.assertFalse(out['tradeApproved']);self.assertFalse(out['isDegiroQuote'])

    def test_sg_latest_bid_only_never_borrows_earlier_ask(self):
        product=dict(Isin=SG_ISIN,Id=1,Currency='EUR',ExchangeCode='CBDE',Status=1)
        earlier=dict(Bid=10,Ask=11,Date=(NOW-timedelta(seconds=30)).isoformat())
        one=dict(Bid=12,Ask=0,Date=NOW.isoformat())
        out=q.parse_sg(product,[earlier,one],SG_ISIN,'EUR',NOW)
        self.assertEqual(out['code'],'ONE_SIDED')
        self.assertTrue(out['bidFresh'])
        self.assertFalse(out['askFresh']);self.assertFalse(out['current'])
        self.assertEqual(out['bid'],'12')
        self.assertEqual(out['bidAt'],NOW.isoformat())
        self.assertIsNone(out['ask']);self.assertIsNone(out['askAt'])
        self.assertFalse(out['tradeApproved']);self.assertFalse(out['isDegiroQuote'])
        stale=q.freshness(out,NOW+timedelta(seconds=91))
        self.assertEqual(stale['code'],'STALE_BID_ONLY')
        self.assertFalse(stale['current'])
        future=q.parse_sg(product,[dict(one,Date=(NOW+timedelta(seconds=1)).isoformat())],SG_ISIN,'EUR',NOW)
        self.assertFalse(future['current']);self.assertFalse(future['bidFresh'])
        for bad in (dict(one,Ask=-1),dict(one,Ask=11),dict(one,Bid=0),dict(one,Ask=None)):
            with self.assertRaises(ValueError):q.parse_sg(product,[earlier,bad],SG_ISIN,'EUR',NOW)
        with self.assertRaises(ValueError):q.parse_sg(product,[one,earlier],SG_ISIN,'EUR',NOW)
        ended=q.parse_sg(dict(product,Status=2),[one],SG_ISIN,'EUR',NOW)
        self.assertEqual(ended['code'],'ENDED');self.assertFalse(ended['current'])

    def test_valuation_difference_is_never_verified_broker_price(self):
        observation = dict(isin=SG_ISIN,currency='EUR',identityVerified=True,
                           kind='issuer-chart',bid='5',ask='6',
                           bidAt=NOW.isoformat(),askAt=NOW.isoformat())
        position = dict(isin=SG_ISIN,currency='EUR',valuationPrice='12')
        diff = q.valuation_comparison(position,observation,NOW)
        self.assertEqual(diff['state'],'OUTSIDE_OBSERVED_SPREAD')
        self.assertEqual(Decimal(diff['differenceToBidPct']),Decimal('140'))
        self.assertFalse(diff['comparable'])
        self.assertFalse(diff['brokerQuoteTimeVerified'])
        self.assertEqual(q.valuation_comparison(dict(position,valuationPrice='5.5'),observation,NOW)['state'],'WITHIN_OBSERVED_SPREAD')
        for p,o,at in ((dict(position,currency='CHF'),observation,NOW),
                       (dict(position,csvLinkConflict=True),observation,NOW),
                       (dict(position,valuationPrice='NaN'),observation,NOW),
                       (position,dict(observation,isin=ISIN),NOW),
                       (position,observation,NOW+timedelta(seconds=91))):
            self.assertEqual(q.valuation_comparison(p,o,at)['state'],'NO_CURRENT_MATCH')

    def test_wrong_currency_identity_and_terminal_status(self):
        for mutate in (lambda r:r.update(isin='WRONG'),lambda r:r['currency'].update(isoCode='CHF'),lambda r:r.update(issuerCompanyName='Wrong')):
            data=snapshot();mutate(data['result'])
            with self.assertRaises(ValueError):q.parse_bnp(data,ISIN,'EUR',NOW)
        data=snapshot();data['result']['config']['isCanceled']=True
        self.assertEqual(q.parse_bnp(data,ISIN,'EUR',NOW)['code'],'ENDED')
        data=snapshot();data['result']['ask']=0
        self.assertEqual(q.parse_bnp(data,ISIN,'EUR',NOW)['code'],'ONE_SIDED')

    def test_secondary_row_uses_exact_identity_and_keeps_gold_parser_strict(self):
        html=Path('test_fixtures/comdirect_sg_quote.html').read_text()
        now=datetime.fromisoformat('2026-10-14T05:00:00+00:00')
        # Existing quote fixture is a public product; replace only its type.
        import comdirect_quotes
        original=comdirect_quotes.parse_page(html,SG_ISIN,now)
        at=datetime.fromisoformat(original['bidAt'])
        result=q.parse_comdirect(html,SG_ISIN,'EUR','Société Générale',at)
        self.assertTrue(result['current']);self.assertFalse(result['tradeApproved'])
        with self.assertRaises(ValueError):q.parse_comdirect(html,ISIN,'EUR','Société Générale',at)
        with self.assertRaises(ValueError):q.parse_comdirect(html,SG_ISIN,'EUR','BNP Paribas',at)
        self.assertFalse(q.freshness(result,at+timedelta(seconds=91))['current'])

    def test_all_five_holdings_are_attempted_and_no_chart_promoted(self):
        old=copy.deepcopy(b._STATE)
        try:
            positions=[dict(isin=ISIN,currency='EUR',positionKey=str(i)) for i in range(5)]
            # Same ISIN and currency is fetched once even across multiple lots.
            b._STATE.update(snapshot={'accounts':[{'positions':positions}]})
            calls=[]
            def observe(p):
                calls.append(p['isin']);return dict(isin=p['isin'],currency='EUR',identityVerified=True,kind='issuer-chart',bid='1',ask='2',bidAt=NOW.isoformat(),askAt=NOW.isoformat())
            b.observation_tick(observe)
            self.assertEqual(calls,[ISIN])
            for p in b._STATE['snapshot']['accounts'][0]['positions']:
                self.assertIn('issuerObservation',p)
                self.assertNotIn('issuerQuote',p)
            b.observation_tick(lambda p:dict(isin='WRONG',currency='EUR'))
            self.assertEqual(b._STATE['snapshot']['accounts'][0]['positions'][0]['issuerObservation']['code'],'SOURCE_UNAVAILABLE')
        finally:b._STATE.clear();b._STATE.update(old)

    def test_public_paths_come_only_from_verified_identity(self):
        q._IDENTITIES.clear();calls=[]
        def get(url,*args):
            calls.append(url);return dict(Isin='WRONG',Id=1,Currency='EUR',ExchangeCode='CBDE',Status=1)
        with patch.object(q,'secondary',side_effect=lambda p,r:r):
            result=q.get_observation(dict(isin=SG_ISIN,currency='EUR',name='SG Synthetic'),get)
        self.assertEqual(len(calls),1)
        self.assertEqual(result['code'],'SOURCE_UNAVAILABLE')


if __name__=='__main__':unittest.main()


class TerminalObservationTests(unittest.TestCase):
    def test_sg_terminal_without_chart_and_exact_identity(self):
        p=dict(isin=SG_ISIN,currency='EUR',source='Société Générale · Direktimport')
        raw=dict(Isin=SG_ISIN,Id=1,Currency='EUR',ExchangeCode='CBDE',Status=8)
        calls=[]
        def get(url):
            calls.append(url)
            return raw
        proof=q.terminal_observation(p,get,NOW)
        self.assertEqual(proof['issuerRawStatus'],8)
        self.assertFalse(proof['settlementConfirmed'])
        self.assertEqual(len(calls),1)
        self.assertIn('/Products/',calls[0])
        for change in ({'Status':0},{'Status':65},{'Isin':'WRONG'},{'Currency':'CHF'}):
            self.assertIsNone(q.terminal_observation(p,lambda url:dict(raw,**change),NOW))
    def test_bnp_explicit_terminal_not_generic_cancellation(self):
        p=dict(isin=ISIN,currency='EUR',source='BNP Paribas · Direktimport')
        data=snapshot()
        data['result']['config']['isKnockedOut']=True
        proof=q.terminal_observation(p,lambda *args:data,NOW)
        self.assertTrue(proof['issuerKnockedOut'])
        self.assertFalse(proof['settlementConfirmed'])
        data=snapshot();data['result']['config']['isCanceled']=True
        self.assertIsNone(q.terminal_observation(p,lambda *args:data,NOW))


class HoldingFreshnessRegressionTests(unittest.TestCase):
    def test_regressing_pair_does_not_retime_evidence(self):
        old=dict(isin=SG_ISIN,currency='EUR',identityVerified=True,kind='issuer-chart',
                 source='test',bid='5',ask='6',bidAt=NOW.isoformat(),askAt=NOW.isoformat(),observedAt=NOW.isoformat())
        p=dict(isin=SG_ISIN,currency='EUR',issuerObservation=old)
        stale=(NOW-timedelta(seconds=140)).isoformat()
        incoming=q.freshness(dict(old,bidAt=stale,askAt=stale),NOW)
        result=q._retain_pair(p,incoming,NOW+timedelta(seconds=89))
        self.assertEqual(result['bidAt'],old['bidAt'])
        self.assertEqual(result['observedAt'],old['observedAt'])
        self.assertFalse(result['tradeApproved'])
        self.assertFalse(q._retain_pair(p,incoming,NOW+timedelta(seconds=91))['current'])
        for change in [dict(ended=True),dict(askAt=None),dict(source='other'),dict(ask='1'),
                       dict(currency='USD'),dict(isin=ISIN),dict(identityVerified=False),
                       dict(bidAt=(NOW+timedelta(seconds=5)).isoformat())]:
            bad=dict(incoming,**change)
            self.assertIs(q._retain_pair(p,bad,NOW),bad)

    def test_chart_slot_never_used_as_quote_time(self):
        calls=[]
        def get(url):
            calls.append(url)
            if 'Products/' in url:
                return dict(Isin=SG_ISIN,Id=1,Currency='EUR',ExchangeCode='CBDE',Status=1)
            return [dict(Bid=1,Ask=2,Date='2020-01-01T12:00:00Z')]
        with patch.dict(q._IDENTITIES,{},clear=True), patch.object(q,'secondary',side_effect=lambda p,v:v):
            with patch.object(q.time,'time',return_value=1234):
                result=q.get_observation(dict(isin=SG_ISIN,currency='EUR',name='SG Synthetic'),get)
        self.assertEqual(len(calls),2)
        self.assertTrue(calls[-1].endswith('productId=1&_=1230000'))
        self.assertFalse(result['current'])
        self.assertTrue(result['bidAt'].startswith('2020-01-01'))

    def test_unambiguous_seconds_and_full_year(self):
        html=Path('test_fixtures/comdirect_sg_quote.html').read_text()
        import re
        html=re.sub(r'\b\d{2}\.\d{2}\.\d{2}\b','14.10.2026',html)
        html=re.sub(r'\b\d{2}:\d{2}\b','10:15:27',html)
        now=datetime.fromisoformat('2026-10-14T08:15:30+00:00')
        result=q.parse_comdirect(html,SG_ISIN,'EUR','Société Générale',now)
        self.assertTrue(result['current'])
        self.assertIn('10:15:27',result['askAt'])

class HoldingSourceRecoveryTests(unittest.TestCase):
    def test_empty_chart_switches_next_slot_only_and_recovers(self):
        calls=[]
        pos=dict(isin=SG_ISIN,currency='EUR',name='SG Synthetic')
        def get(url):
            calls.append(url)
            if 'Products/' in url:
                return dict(Isin=SG_ISIN,Id=1,Currency='EUR',ExchangeCode='CBDE',Status=1)
            if '&_=' in url:
                return []
            return [dict(Date=datetime.now(timezone.utc).isoformat(),Bid=1,Ask=2)]
        with patch.dict(q._IDENTITIES,{},clear=True), patch.object(q,'secondary',side_effect=lambda p,v:v):
            first=q.get_observation(pos,get)
            self.assertEqual(first['code'],'EMPTY_CHART')
            self.assertFalse(first['current'])
            pos['issuerObservation']=first
            second=q.get_observation(pos,get)
            self.assertTrue(second['current'])
            self.assertFalse(second['tradeApproved'])
            self.assertEqual(len(calls),3)
            self.assertTrue(calls[-1].endswith('?productId=1'))
            pos['issuerObservation']=dict(first,canonicalChart=True)
            self.assertFalse(q.get_observation(pos,get)['current'])
            self.assertIn('&_=',calls[-1])
            self.assertEqual(len(calls),4)

    def test_stale_single_side_never_approves_a_pair(self):
        data=snapshot()
        data['result']['ask']=0
        result=q.parse_bnp(data,ISIN,'EUR',NOW+timedelta(seconds=120))
        self.assertEqual(result['code'],'STALE_BID_ONLY')
        self.assertFalse(result['current'])
        self.assertFalse(result['tradeApproved'])

class SecondaryCoverageTests(unittest.TestCase):
    def setUp(self):
        self.html=Path('test_fixtures/comdirect_sg_quote.html').read_text()
        self.now=datetime.fromisoformat('2026-10-13T19:59:12+00:00')
        self.primary=dict(identityVerified=True,isin=SG_ISIN,currency='EUR',kind='issuer-chart',ended=False)

    def parse(self,html,**changes):
        return q.parse_comdirect(html,SG_ISIN,'EUR','Société Générale',self.now,dict(self.primary,**changes))

    def test_separate_currency_proof(self):
        other=self.html.replace('Währung EUR','Währung USD')
        with self.assertRaisesRegex(ValueError,'currency'):
            self.parse('Aktuell 10 EUR '+other)
        row=other.replace('<td data-label="Geld">','<td data-label="Währung">EUR</td><td data-label="Geld">')
        self.assertTrue(self.parse(row)['current'])
        for change in [dict(isin=ISIN),dict(currency='USD'),dict(ended=True),dict(identityVerified=False)]:
            with self.assertRaisesRegex(ValueError,'currency'):
                self.parse(row,**change)
        for bad in [row.replace('>EUR<','>USD<'),self.html.replace('5,44</td>','5,44 USD</td>'),
                    row.replace('LT Societe Generale','LT BNP Paribas'),row+row]:
            with self.assertRaises(ValueError):
                self.parse(bad)

    def test_dated_single_cannot_make_pair(self):
        single=self.parse(self.html.replace('5,44</td>','--</td>'))
        self.assertTrue(single['bidFresh'])
        self.assertIsNone(single['askAt'])
        self.assertIsNone(single['ask'])
        self.assertFalse(single['current'])
        self.assertFalse(single['tradeApproved'])
        self.assertEqual(q.freshness(single,self.now+timedelta(seconds=100))['code'],'STALE_BID_ONLY')

    def test_id_errors_are_distinct(self):
        for a,bad,why in [('WKN:','X:','header'),('ISIN '+SG_ISIN,'ISIN '+ISIN,'terms'),
                          ('Société Générale','Other','issuer')]:
            with self.assertRaisesRegex(ValueError,why):
                self.parse(self.html.replace(a,bad))

    def test_independent_monitors_share_one_read_per_tick(self):
        old=copy.deepcopy(b._STATE)
        try:
            p=dict(isin=SG_ISIN,currency='EUR')
            rows=[p,dict(p,csvLinkConflict=True)]
            b._STATE.update(snapshot={'accounts':[{'positions':[r]} for r in rows]})
            calls=[]
            def get(_):
                calls.append(1)
                at=datetime.now(timezone.utc).isoformat()
                return dict(isin=SG_ISIN,currency='EUR',identityVerified=True,bid='1',ask='2',
                    bidAt=at,askAt=at if len(calls)==2 else None)
            for i in range(3):
                b.observation_tick(get)
                watches=[r['issuerObservation']['holdingWatch'] for r in rows]
                self.assertEqual([w['missingRuns'] for w in watches],[[1,1],[0,2],[1,3]][i])
                self.assertEqual(bool(watches[0]['lastPairAt']),i>0)
                self.assertIsNone(watches[1]['lastPairAt'])
            self.assertEqual(len(calls),3)
        finally:
            b._STATE.clear();b._STATE.update(old)

class MonitorProjectionTests(unittest.TestCase):
    def test_exact_venue_and_primary_required(self):
        html=Path('test_fixtures/comdirect_sg_quote.html').read_text().replace('Währung EUR','Währung USD')
        heading='Kursdaten Börse LT Societe Generale Geld 5,43 Brief 5,44 Aktuell 5,44 EUR '
        html=html.replace('Stammdaten ',heading+'Stammdaten ')
        now=datetime.fromisoformat('2026-10-13T19:59:10+00:00')
        direct=dict(isin=SG_ISIN,kind='issuer-chart',currency='EUR',ended=False,identityVerified=True)
        def parse(body,source):
            return q.parse_comdirect(body,SG_ISIN,'EUR','Société Générale',now,source)
        self.assertTrue(parse(html,direct)['current'])
        for body,source in [(html,None),(html,dict(direct,currency='USD')),
                (html.replace(heading,heading.replace('LT Societe Generale','Stuttgart')),direct),
                (html.replace('5,44 EUR','5,44 USD'),direct),
                (html.replace('5,44</td>','5,44 USD</td>'),direct)]:
            with self.assertRaises(ValueError):
                parse(body,source)

    def test_monitor_sample_and_secondary_aging(self):
        at=NOW.isoformat()
        single=dict(bid='1',ask=None,bidAt=at,currency='EUR')
        key=dict(isin=SG_ISIN,currency='EUR')
        raw=dict(**key,identityVerified=False,secondaryState='ONE_SIDED',secondarySingle=single,
                 holdingWatch=dict(checkedAt=at,missingRuns=4))
        position=dict(**key,issuerObservation=q.freshness(raw,NOW))
        snapshot=dict(fresh=True,snapshot={'accounts':[{'positions':[position]}]})
        def report(rows,now=NOW):
            return b.monitor_coverage(snapshot,rows,now)
        self.assertIsNone(report(None)['activeInstrumentMatches'])
        for product,active,want in [(key,True,1),(dict(key,isin=ISIN),True,0),
                                    (dict(key,currency='CHF'),True,0),(key,False,0)]:
            out=report(dict(status='observed',items=[dict(active=active,product=product)]))
            self.assertEqual(out['activeInstrumentMatches'],want)
            self.assertNotIn(SG_ISIN,str(out))
            self.assertEqual(out['currentBidOnly'],1)
            self.assertEqual(out['currentPairs'],0)
            self.assertEqual(out['checkedWithin90s'],1)
            self.assertEqual(out['threeOrMoreMisses'],1)
        later=NOW+timedelta(seconds=91)
        position['issuerObservation']=q.freshness(dict(raw,secondaryState='UNTRUSTED_STRING'),later)
        out=report(None,later)
        self.assertEqual(out['currentBidOnly'],0)
        self.assertEqual(out['checkedWithin90s'],0)
        self.assertEqual(out['secondaryGaps'],{'UNKNOWN':1})


class HoldingIsolationTests(unittest.TestCase):
    def test_venue_scope(self):
        prefix='Kursdaten Börse LT Societe Generale Geld 1 Brief 2 '
        self.assertFalse(q._same_venue_eur(prefix+'Börse Stuttgart Geld 1 Brief 2 Aktuell 1 EUR Stammdaten X','LT Societe Generale'))

    def test_attribute_variants(self):
        html=Path('test_fixtures/comdirect_sg_quote.html').read_text()
        now=datetime.fromisoformat('2026-10-13T19:59:10+00:00')
        def parse(h):
            return q.parse_comdirect(h,SG_ISIN,'EUR','Société Générale',now)
        changed=html.replace('data-label="LiveTrading"','data-label = "LiveTrading"')
        self.assertTrue(parse(changed)['current'])
        with self.assertRaises(ValueError):
            parse(changed+html)
        with self.assertRaises(ValueError):
            parse(html.replace('data-label="LiveTrading"','data-label="Other" data-label="LiveTrading"'))

    def test_same_key_separate_prior_pairs(self):
        old=copy.deepcopy(b._STATE)
        try:
            now=datetime.now(timezone.utc)
            at=now.isoformat()
            earlier=(now-timedelta(hours=2)).isoformat()
            p=dict(isin=SG_ISIN,currency='EUR',name='SG Test')
            pair=dict(isin=SG_ISIN,currency='EUR',kind='issuer-chart',source='issuer',
                identityVerified=True,bid='1',ask='2',bidAt=at,askAt=at,ended=False)
            for first in (True,False):
                rows=[dict(p,issuerObservation=pair),dict(p)]
                calls=[]
                def reader(pos):
                    calls.append(1)
                    return q._retain_pair(pos,q.freshness(dict(pair,bidAt=earlier,askAt=earlier)))
                b._STATE.update(snapshot={'accounts':[{'positions':[r]} for r in (rows if first else rows[::-1])]})
                b.observation_tick(reader)
                self.assertEqual(len(calls),1)
                self.assertEqual([r['issuerObservation']['current'] for r in rows],[True,False])
                self.assertEqual(rows[0]['issuerObservation']['bidAt'],at)
        finally:
            b._STATE.clear();b._STATE.update(old)
