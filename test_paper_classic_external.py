import unittest
from datetime import datetime
from decimal import Decimal
from unittest.mock import patch

import adaptive_learning as learn
import paper_classic_writer as writer


class ExternalClassicTest(unittest.TestCase):
    def test_collection_can_only_validate_before_activation(self):
        s=learn.initial(writer.EARLIEST)
        # Even the strongest possible selection result may only nominate a candidate.
        score=dict(scenarios={'stress':{'improvementPct':.02}})
        with patch.object(learn,'metrics',return_value=score),patch.object(learn,'sufficient',return_value=True),patch.object(learn,'advantage',return_value=True):
            selected=learn.transition(s,[],s['selectionEnds'])
        self.assertEqual((selected['phase'],selected['active']),('validation','baseline'))
        self.assertGreaterEqual(selected['validationEnds'],s['selectionEnds']+42*learn.DAY)
        rejected=learn.transition(s,[],s['selectionEnds'])
        self.assertEqual((rejected['phase'],rejected['active']),('cooldown','baseline'))

    def test_closing_date_and_entry_balance_tampering(self):
        end=datetime.fromtimestamp(writer.study_end(writer.EARLIEST)/1000,writer.ZONE)
        self.assertEqual(end.strftime('%Y-%m-%d %H:%M'),'2027-01-07 16:00')
        with self.assertRaises(ValueError):
            writer.reconcile_entry(800,dict(cash=400,equity=798),dict(quantity=51,ledgerFeesEur=1,
                ledgerCostsDebited=1.255,allocated=510),dict(bid=9.9,ask=10))

    def test_missing_quotes_reach_original_writer_boundary(self):
        import hashlib
        import json
        import sqlite3
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        import sys
        import paper_classic_handset as handset
        from test_paper_entry_pipeline import ISIN

        proof = 'synthetic-policy'
        bars = {tf: [{'synthetic': tf}] for tf in ('1m','5m','15m','30m','1h','4h')}
        quote = {'isin': ISIN, 'found': False, 'productVerified': False}
        now = writer.EARLIEST + 4*3600000
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'policy.json').write_text(proof)
            (root/'products.json').write_text(json.dumps({'products': [{'isin': ISIN}]}))
            (root/'owner').write_text('synthetic-owner')
            with sqlite3.connect(root/'ledger.sqlite3') as db:
                db.execute('CREATE TABLE writer_identity(cohort,owner)')
                db.execute('INSERT INTO writer_identity VALUES(?,?)', (writer.COHORT,'synthetic-owner'))
            with patch.object(writer, 'ROOT', root), patch.object(handset, 'PROOF', hashlib.sha256(proof.encode()).hexdigest()), patch.object(handset.time, 'time', return_value=now/1000), patch.object(writer.simulation.background_push, 'degiro_session', return_value='trading'), patch.dict(sys.modules, {'technical_candles': SimpleNamespace(MINUTES=bars)}), patch.object(handset, 'bars', side_effect=bars.__getitem__), patch.object(handset, 'get_issuer_quote', return_value=quote), patch.object(handset, 'fresh_spot', return_value={'synthetic': True}), patch.object(writer, 'book', return_value={'status': 'observed'}) as book:
                self.assertEqual(handset.live(), {'status': 'observed'})
                book.assert_called_once()
                self.assertEqual(book.call_args.args[1]['quotes'], {ISIN: quote})
                self.assertEqual(book.call_args.args[1]['bundle']['history']['bars_by_tf'], bars)

    def test_original_no_quote_neutral_and_directional_are_distinct(self):
        import copy
        import tempfile
        import sqlite3
        from pathlib import Path
        from datetime import timezone
        from test_paper_entry_pipeline import EntryPipelineTests

        now = writer.EARLIEST + 4*3600000
        _, fixture = EntryPipelineTests().fixture()
        fixture.update(dataAt=now, analysisBarAt=now-300000, learningPolicy='synthetic-baseline')
        bundle = {'spots': {'xaus': fixture['price'], 'is_genuine_xauusd_spot': True,
                  'xaus_is_spot': True, 'spot_price_as_of': datetime.fromtimestamp(now/1000,timezone.utc).isoformat()}}
        for side in ('NEUTRAL', 'SHORT'):
            for profile, capital in writer.CAPITAL.items():
                with self.subTest(side=side,profile=profile), tempfile.TemporaryDirectory() as directory, sqlite3.connect(Path(directory)/'synthetic.sqlite3') as db:
                    writer.initialize(db)
                    ledger = writer.profiles.Ledger(writer.Adapter(db),profile)
                    start=now-1000; end=writer.study_end(now)
                    ctl=dict(version='paper-four-v1',portfolio=profile,startAt=start,enabled=True,status='scheduled',
                             initialCapital=capital,cash=capital,equity=capital,currency='EUR',dayOpeningEquity=capital,
                             dayProfit=0,totalProfit=0,realizedProfit=0,endAt=end,campaign=writer.COHORT)
                    ledger.execute('INSERT INTO bob_paper_control VALUES(1,%s)',(writer.encoded(ctl),))
                    market=copy.deepcopy(fixture)
                    if side=='NEUTRAL':
                        market.update(direction='NEUTRAL',plan=None,score=50)
                    elif profile in writer.profiles._PAPER_CAMPAIGN_GATES:
                        source,distance=writer.profiles._PAPER_CAMPAIGN_GATES[profile]
                        plan=dict(market['plan'],source=source,experimental=True,entrySuitable=True)
                        gate=dict(paperOnly=True,paperProfile=profile,spotDistance=distance,maxSignalMinutes=30,maxDeviationAtr=1.5,allowed=True)
                        market['paperCampaignEntries']={profile:dict(version='campaign-entry-v1',paperOnly=True,profile=profile,source=source,gate=gate,plan=plan)}
                    elif profile=='ema3000nov':
                        market['relaxedPaper']=dict(version='ema25-paper-v1',paperOnly=True,gate=dict(paperOnly=True,maxDeviationAtr=2.5,allowed=True),
                                                    plan=dict(market['plan'],source='ema25-paper-v1',experimental=True))
                    else:
                        market['paperNoEmaEntry']=dict(plan=market['plan'],entryPlanState={'state':'ready'})
                    market=writer.account_market(profile,market)
                    self.assertEqual(market['plan'] is not None,side=='SHORT')
                    policy=dict(writer.profiles.POLICIES[profile],campaign_end=end,start_at=start,campaign_id=writer.COHORT)
                    with patch.object(writer.simulation.background_push,'degiro_session',return_value='trading'):
                        writer.simulation.run_once(ledger,bundle,market,{'choices':[],'reasons':['synthetic missing quote']},{},now,policy)
                    control=ledger.execute('SELECT payload FROM bob_paper_control WHERE id=1').fetchone()[0]
                    self.assertEqual(control['checkedAt'],now)
                    self.assertEqual(control['lastDirection'],side)
                    self.assertEqual(control['cash'],capital)
                    self.assertFalse(control.get('activeCase'))
                    self.assertEqual(ledger.execute('SELECT COUNT(*) FROM bob_paper_cases').fetchone()[0],0)
                    if side=='SHORT': self.assertIn('Kein passendes belegtes Produkt',control['reason'])
                    else: self.assertNotIn('Produkt',control['reason'])

    def test_original_missing_exit_bid_is_pending_and_settles_once_after_reopen(self):
        import copy
        import sqlite3
        import tempfile
        from pathlib import Path
        from datetime import timezone
        import paper_ledger_costs as costs
        from test_paper_entry_pipeline import EntryPipelineTests
        sim=writer.simulation
        q,market=EntryPipelineTests().fixture()
        now=writer.EARLIEST+4*3600000
        market.update(dataAt=now,analysisBarAt=now-300000,learningPolicy='synthetic-baseline')
        def quote(t,bid,ask):
            obj=copy.deepcopy(q); at=datetime.fromtimestamp(t/1000,timezone.utc).isoformat()
            for k in ('bidAt','askAt','quoteAt','checkedAt'): obj[k]=at
            obj.update(bid=bid,ask=ask,price=ask)
            for c in obj['conditions'].values(): c.update(at=at,reviewedAt=at,dateText='07.12.2026')
            obj['leverageCalculation']['inputs'].update(basisAt=at,fxDataAt=at,fxEffectiveAt=at)
            return obj
        choice=dict(isin=q['isin'],scope='XAU/USD',direction='SHORT',koGuardRequired=True)
        entry_quote=quote(now,9.9,10)
        self.assertIsNotNone(sim.fresh_quote(entry_quote,now,q['isin']))
        for profile,capital in writer.CAPITAL.items():
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as directory:
                path=Path(directory)/'synthetic.sqlite3'; start=now-1000; end=writer.study_end(now)
                policy=dict(writer.profiles.POLICIES[profile],campaign_end=end,start_at=start,campaign_id=writer.COHORT)
                with sqlite3.connect(path) as db:
                    db.create_function('to_timestamp',1,lambda x:x)
                    writer.initialize(db); ledger=writer.profiles.Ledger(writer.Adapter(db),profile)
                    case=sim.new_case(market,choice,entry_quote,now,cash=capital*policy['exposure_fraction'],cost_model=costs.MODEL)
                    n=case['quantity']; case['profile']=profile
                    self.assertGreater(n,0)
                    ctl=dict(version='paper-four-v1',portfolio=profile,startAt=start,enabled=True,status='running',initialCapital=capital,
                             cash=capital-case['allocated'],equity=capital,currency='EUR',dayOpeningEquity=capital,dayProfit=0,totalProfit=0,
                             realizedProfit=0,endAt=end,campaign=writer.COHORT,activeCase=case['id'])
                    costs.apply(ctl,case); sim.capital_snapshot(ctl,case,entry_quote,now); initial_cash=ctl['cash']
                    ledger.execute('INSERT INTO bob_paper_control VALUES(1,%s)',(writer.encoded(ctl),))
                    ledger.execute('INSERT INTO bob_paper_cases(id,day,started_at,payload) VALUES(%s,%s,%s,%s)',(case['id'],case['day'],now/1000,writer.encoded(case)))
                    stop_market=dict(market,price=market['plan']['stop'],dataAt=now+30000)
                    with patch.object(sim.background_push,'degiro_session',return_value='trading'):
                        sim.run_once(ledger,{},stop_market,{'choices':[]},{},now+30000,policy)
                    pending=ledger.execute('SELECT payload FROM bob_paper_cases WHERE id=%s',(case['id'],)).fetchone()[0]
                    state=ledger.execute('SELECT payload FROM bob_paper_control WHERE id=1').fetchone()[0]
                    self.assertEqual(pending['pendingUnits'],n)
                    self.assertEqual(pending['cashReleased'],0)
                    self.assertEqual(state['cash'],initial_cash)
                    self.assertFalse(pending['productReturnKnown'])
                    self.assertEqual(ledger.execute('SELECT COUNT(*) FROM bob_paper_cases WHERE closed_at IS NULL').fetchone()[0],1)
                with sqlite3.connect(path) as db:
                    db.create_function('to_timestamp',1,lambda x:x)
                    ledger=writer.profiles.Ledger(writer.Adapter(db),profile); later=now+60000
                    with patch.object(sim.background_push,'degiro_session',return_value='trading'):
                        sim.run_once(ledger,{},dict(stop_market,dataAt=later),{'choices':[]},{q['isin']:quote(later,9.5,9.6)},later,policy)
                    settled=ledger.execute('SELECT payload FROM bob_paper_cases WHERE id=%s',(case['id'],)).fetchone()[0]
                    state=ledger.execute('SELECT payload FROM bob_paper_control WHERE id=1').fetchone()[0]
                    self.assertEqual(settled['pendingUnits'],0)
                    self.assertEqual(settled['bookedUnits'],n)
                    self.assertEqual(settled['cashReleased'],n*9.5)
                    self.assertAlmostEqual(state['cash'],initial_cash+n*9.5-1-n*9.5*.0005,places=8)
                    self.assertEqual(ledger.execute('SELECT COUNT(*) FROM bob_paper_cases WHERE closed_at IS NULL').fetchone()[0],0)
                with sqlite3.connect(path) as db:
                    ledger=writer.profiles.Ledger(writer.Adapter(db),profile)
                    reread=ledger.execute('SELECT payload FROM bob_paper_cases WHERE id=%s',(case['id'],)).fetchone()[0]
                    self.assertEqual(reread,settled)
                    self.assertEqual([event['kind'] for event in reread['events']].count('deferred-sale'),1)

    def test_transient_issuer_failures_are_isolated_without_fabricated_quotes(self):
        from concurrent.futures import ThreadPoolExecutor
        from urllib.error import HTTPError, URLError
        import paper_classic_handset as handset

        good = dict(found=True, productVerified=True, bid=9.9, ask=10.0)
        def provider(isin):
            if isin == 'synthetic-a':
                raise TimeoutError('synthetic')
            return good
        identifiers = ('synthetic-a', 'synthetic-b', 'synthetic-c')
        with patch.object(handset, 'get_issuer_quote', side_effect=provider), ThreadPoolExecutor(3) as pool:
            quotes = dict(zip(identifiers, pool.map(handset.collect_issuer_quote, identifiers)))
        self.assertEqual(quotes['synthetic-b'], good)
        self.assertEqual(quotes['synthetic-c'], good)
        self.assertFalse(quotes['synthetic-a']['eligible'])
        self.assertNotIn('bid', quotes['synthetic-a'])
        for error in (TimeoutError(), URLError(TimeoutError()), HTTPError('https://example.invalid',503,'',{},None)):
            with self.subTest(error=error), patch.object(handset, 'get_issuer_quote', side_effect=error), ThreadPoolExecutor(3) as pool:
                missing = list(pool.map(handset.collect_issuer_quote, identifiers))
                self.assertEqual(len(missing), len(identifiers))
                for result in missing:
                    self.assertFalse(result['productVerified'])
                    self.assertFalse(result['fresh'])
                    self.assertNotIn('bidAt', result)
                    self.assertNotIn('ask', result)

    def test_issuer_permission_and_integrity_errors_remain_fail_closed(self):
        from urllib.error import HTTPError, URLError
        import paper_classic_handset as handset

        for error in (PermissionError(), ValueError(), URLError('invalid certificate'), HTTPError('https://example.invalid',403,'',{},None)):
            with self.subTest(error=error), patch.object(handset, 'get_issuer_quote', side_effect=error):
                with self.assertRaises(type(error)):
                    handset.collect_issuer_quote('synthetic-a')
