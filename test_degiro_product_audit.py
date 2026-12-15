"""Regression checks for strict private active-list product monitoring."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

import degiro_product_audit as audit

NOW = datetime(2026, 10, 13, 9, 5, tzinfo=ZoneInfo("Europe/Zurich")).timestamp()*1000
ISIN = "DE000FG4JXV7"
GEN = "2026-10-13T07:00:00+00:00"


def iso(ms):
    return datetime.fromtimestamp(ms/1000,ZoneInfo("Europe/Zurich")).isoformat()


def provider(now=NOW):
    return {
        "isin": ISIN, "productVerified": True, "found": True,
        "marketOpen": True, "bid": 6.0, "ask": 6.02,
        "bidAt": iso(now-5000), "askAt": iso(now-4500),
        "leverage": 18.4, "leverageAt": iso(now-3000),
        "checkedAt": iso(now), "currency": "EUR", "source": "SG",
        "metadata": {"underlying": "XAU/USD", "underlyingType": "SPOT",
            "status": 1, "direction": "SHORT", "currency": "EUR",
            "ko": 4200., "strike": 4250., "ratio": .1,
            "maturity": "2026-12-18", "termsFixed": True},
    }


def feed():
    return {"listOrigin": "degiro-screenshot", "listUploadedAt": GEN,
            "products": [{"isin":ISIN, "productDirection":"SHORT", "isinConfirmed":True}]}


class ProductAuditTests(unittest.TestCase):
    def test_list_coverage_separates_exclusions_from_spot_data(self):
        items = [
            dict(isin="DE000FG4JXV7", state="analysis-evidence-complete", missing=[]),
            dict(isin="DE000FH0S6S7", state="incomplete", missing=["future","underlying","quote"]),
            dict(isin="DE000SX8A3X6", state="analysis-evidence-complete", missing=[],
                 dataQuoteSource="Swissquote · Swiss DOTS"),
            dict(isin="DE000SJ0QN03", state="incomplete", missing=["quote"],
                 issuerVenue="Swiss DOTS (CHF)"),
            dict(isin="DE000PU0D101", state="excluded-factor", missing=["factor"]),
            dict(isin="DE000FH05XW4", state="terminated", missing=["terminated"]),
            dict(isin="DE000FB1KRE4", state="incomplete", missing=["quote"]),
        ]
        report = dict(status="ok", total=len(items), items=items)
        result = audit.list_coverage(report)
        self.assertEqual([result[k] for k in ("spotDataComplete","future","swissDots",
                                             "factor","terminated","open")], [1,1,2,1,1,1])
        self.assertEqual(result["futureOpenFields"], 1)
        self.assertEqual(result["swissDotsOpenFields"], 1)
        self.assertFalse(result["tradeApproved"])
        self.assertIsNone(audit.list_coverage(dict(report, status="stale")))
        self.assertIsNone(audit.list_coverage(dict(report, total=8)))
        self.assertIsNone(audit.list_coverage(dict(report, items=items[:-1]+[items[0]])))


    def test_failed_sg_discovery_and_bnp_fallback_have_distinct_origins(self):
        q = provider()
        q.update(source="comdirect Informer · öffentliche Produktdaten",
                 found=False, quoteFailureCode="HTTP_404",
                 issuerResearch=dict(
                     source="BNP Paribas · öffentliche Produktrecherche",
                     quoteFailureCode="HTTP_404",
                     sgDiscovery=dict(attempted=True, verified=False,
                                      failureCode="SG_SOURCE_UNAVAILABLE")))
        row = audit.examine(feed()["products"][0], q, NOW)
        origin = row["sourceStatusEvidence"]
        self.assertEqual(origin["issuerQuoteFailureProvider"], "BNP")
        self.assertEqual(origin["issuerQuoteFailureCode"], "HTTP_404")
        self.assertEqual(origin["sgFailureCode"], "SG_SOURCE_UNAVAILABLE")
        self.assertFalse(row["tradeApproved"])

        # The pre-fix path never attempted SG, so BNP 404 is not an SG error.
        old = dict(q, issuerResearch=dict(q["issuerResearch"]))
        del old["issuerResearch"]["sgDiscovery"]
        old_result = audit.examine(feed()["products"][0], old, NOW)
        self.assertIsNone(old_result["sourceStatusEvidence"]["sgFailureCode"])
        self.assertEqual(old_result["sourceStatusEvidence"]["issuerQuoteFailureProvider"], "BNP")

        direct = dict(provider(), source="Société Générale · Direktimport",
                      found=False, quoteFailureCode="SG_SOURCE_UNAVAILABLE")
        direct_result = audit.examine(feed()["products"][0], direct, NOW)
        self.assertEqual(direct_result["sourceStatusEvidence"]["sgFailureCode"],
                         "SG_SOURCE_UNAVAILABLE")
        self.assertEqual(direct_result["sourceStatusEvidence"]["issuerQuoteFailureProvider"], "SG")

    def test_terminated_original_handset_history_is_visible_but_not_trade_evidence(self):
        from unittest.mock import patch

        terminal='DE000FE6B3G9'
        active='DE000SX7PE82'
        factor='DE000FG8K0P8'
        original_terminal={'isin':terminal,'state':'terminated','tradeApproved':False,
                           'missing':['terminated','venue'],'quoteSourceAt':None,
                           'sourceStatusEvidence':{'issuerVerified':True,'issuerTerminal':True}}
        original_active={'isin':active,'state':'incomplete','tradeApproved':False,
                         'missing':['quote','quote-time','leverage','leverage-time']}
        original_factor={'isin':factor,'state':'excluded-factor','tradeApproved':False,
                         'missing':['factor']}
        source={'status':'ok','lastCheckedAt':iso(NOW),'listUploadedAt':GEN,
                'readOnly':True,'items':[original_terminal,original_active,original_factor]}
        stored={'listOrigin':'degiro-screenshot','listUploadedAt':GEN,
                'products':[{'isin':terminal},{'isin':active},{'isin':factor}]}

        class Db:
            def execute(self,sql):
                self.answer=(source,) if 'bob_degiro_product_audit' in sql else (stored,)
                return self
            def fetchone(self):
                return self.answer

        observed={
            terminal:{'code':'PARTIAL','fields':{'Geld':'4,84','Währung':'CHF'},
                      'observedAt':iso(NOW-120000),'missingFields':['Brief','Hebel'],
                      'researchOnly':True,'verified':False,'tradeApproved':False,
                      'sourceTime':None,'executionConfirmed':False},
            active:{'code':'PARTIAL','fields':{'Geld':'35,47','Brief':'35,48',
                      'Währung':'EUR','Handelsplatz':'Example OTC','Anzeigezeit':'13/10/2026 09:04'},
                      'observedAt':iso(NOW-40_000),'receivedAt':iso(NOW-30_000),
                      'researchOnly':True,'verified':False,
                      'tradeApproved':False,'sourceTime':None,'executionConfirmed':False},
            factor:{'code':'COMPLETE','fields':{'Geld':'99,00'},
                    'researchOnly':True,'tradeApproved':False},
        }
        with patch('android_observations.research_summary',return_value=observed),\
             patch('product_list_study.listed',return_value=[]),\
             patch('product_list_study.summaries',return_value={}):
            report=audit.read(Db(), NOW)
        byisin={row['isin']:row for row in report['items']}
        ended=byisin[terminal]
        self.assertEqual(ended['state'],'terminated')
        self.assertEqual(ended['missing'],['terminated'])
        self.assertFalse(ended['tradeApproved'])
        self.assertIsNone(ended['quoteSourceAt'])
        self.assertTrue(ended['handsetObservation']['historicalOnly'])
        self.assertTrue(ended['handsetObservation']['terminalAtAudit'])
        self.assertEqual(ended['handsetObservation']['fields']['Geld'],'4,84')
        self.assertIsNone(ended['handsetObservation']['sourceTime'])
        self.assertFalse(ended['handsetObservation']['tradeApproved'])
        self.assertTrue(byisin[active]['handsetObservation']['historicalOnly'])
        self.assertFalse(byisin[active]['handsetObservation']['terminalAtAudit'])
        self.assertNotIn('handsetObservation',byisin[factor])
        self.assertEqual(byisin[active]['brokerDisplayQuote']['bid'],35.47)
        self.assertFalse(byisin[active]['brokerDisplayQuote']['current'])
        self.assertEqual(byisin[active]['missing'],original_active['missing'])
        self.assertNotIn('brokerDisplayQuote',byisin[factor])
        self.assertNotIn('brokerDisplayQuote',ended)
        self.assertNotIn('brokerDisplayQuote',original_active)
        self.assertEqual(report['handsetReadCount'],3)
        self.assertEqual(report['handsetReconciliation']['eligible'],1)
        self.assertEqual(report['handsetReconciliation']['readerComplete'],0)
        self.assertEqual(report['handsetReconciliation']['readerPartialOrFailed'],1)
        self.assertEqual(report['handsetReconciliation']['independentOpen'],1)
        self.assertEqual(byisin[active]['handsetReconciliation']['visibleButUnverified'],['quote'])
        self.assertNotIn('handsetReconciliation',byisin[factor])
        self.assertNotIn('handsetReconciliation',ended)
        # No persistent source record may be silently mutated by this read.
        self.assertNotIn('handsetObservation',original_terminal)
        self.assertEqual(original_terminal['missing'],['terminated','venue'])

    def test_future_reconciliation_separates_scope_from_field_gaps(self):
        item = dict(isin=ISIN, missing=['future','underlying','quote','quote-time'],
                    fieldRecovery=dict(isin=ISIN, observations=dict(underlying=dict(
                        value='Gold Future 12/2026 (COMEX) USD',conditionVerified=True))),
                    handsetObservation=dict(fields={'Geld':'12,34','Brief':'12,35','Währung':'EUR'},
                       latestReadReceipt=dict(code='COMPLETE',hasObservation=True)))
        out = audit.handset_reconciliation(item)
        self.assertEqual(out['readerState'],'complete')
        self.assertEqual(out['analysisScope'],'future-research-only')
        self.assertEqual(out['scopeExclusions'],['future','underlying'])
        self.assertEqual(out['openFieldEvidence'],['quote','quote-time'])
        self.assertEqual(out['observedUnderlying'],'Gold Future 12/2026 (COMEX) USD')
        self.assertEqual(out['independentEvidenceMissing'],item['missing'])
        self.assertFalse(out['tradeApproved'])
        self.assertFalse(out['sourceTimeConfirmed'])
        item['fieldRecovery']['isin']='WRONG'
        self.assertIsNone(audit.handset_reconciliation(item)['observedUnderlying'])

    def test_nested_sg_stage_survives_portal_metadata(self):
        q = provider()
        q.update(source='comdirect Informer',found=False,
                 issuerResearch=dict(source='Société Générale · Direktimport',
                    quoteFailureCode='SG_SOURCE_UNAVAILABLE',lastSourceFailureStage='properties'))
        out = audit.examine(feed()['products'][0],q,NOW)
        self.assertEqual(out['sourceStatusEvidence']['sgLastFailureStage'],'properties')
        q['issuerResearch']['lastSourceFailureStage']='unrecognised'
        self.assertIsNone(audit.examine(feed()['products'][0],q,NOW)['sourceStatusEvidence']['sgLastFailureStage'])

    def test_handset_reconciliation_does_not_promote_screen_fields(self):
        from copy import deepcopy
        item = {'state':'incomplete',
                'missing':['quote','quote-time','leverage','leverage-time','ko','ko-time','identity'],
                'handsetObservation':{
                    'fields':{'Geld':'1,00','Brief':'1,01','Währung':'EUR',
                              'Hebel':'12','KO-Schwelle':'4000','Anzeigezeit':'13/10/2026 09:05'},
                    'latestReadReceipt':{'code':'COMPLETE','hasObservation':True},
                    'sourceTime':None}}
        original=deepcopy(item)
        result=audit.handset_reconciliation(item)
        self.assertEqual(result['readerState'],'complete')
        self.assertEqual(result['visibleButUnverified'],['quote','leverage','ko'])
        self.assertEqual(result['independentEvidenceMissing'],item['missing'])
        self.assertTrue(result['displayedTimePresent'])
        self.assertFalse(result['sourceTimeConfirmed'])
        self.assertFalse(result['tradeApproved'])
        self.assertEqual(item,original)
        item['handsetObservation']['latestReadReceipt']={'code':'READ_TIMEOUT','hasObservation':False}
        result=audit.handset_reconciliation(item)
        self.assertEqual(result['readerState'],'partial-or-failed')
        self.assertEqual(result['visibleButUnverified'],['quote','leverage','ko'])
        self.assertEqual(audit.handset_reconciliation({'missing':[]})['readerState'],'not-observed')

    def test_broker_display_quote_is_separate_historical_evidence(self):
        from copy import deepcopy
        item = dict(isin=ISIN, state='incomplete', nativeCurrency='EUR',
                    missing=['quote','quote-time','leverage','market-status'],
                    quoteSourceAt=None, tradeApproved=False,
                    brokerVenueEvidence=dict(venue='Societe Generale OTC'),
                    handsetObservation=dict(code='COMPLETE', researchOnly=True,
                        historicalOnly=True, tradeApproved=False, executionConfirmed=False,
                        sourceTime=None, observedAt=iso(NOW-40_000), receivedAt=iso(NOW-30_000),
                        fields={'Geld':'13,06','Brief':'13,07','Währung':'EUR',
                                'Handelsplatz':'SOCIETE GENERALE OTC','Anzeigezeit':'13/10/2026 09:04'}))
        original = deepcopy(item)
        proof = audit.broker_display_quote(item,NOW)
        self.assertEqual((proof['isin'],proof['bid'],proof['ask']), (ISIN,13.06,13.07))
        self.assertEqual(proof['displayedTime'],'13/10/2026 09:04')
        self.assertEqual(proof['observedAt'],item['handsetObservation']['observedAt'])
        self.assertIsNone(proof['sourceTime'])
        self.assertIsNone(proof['displayTimezone'])
        for key in ('tradeApproved','executionConfirmed','rankingsEligible','current'):
            self.assertFalse(proof[key])
        self.assertTrue(proof['historicalOnly'])
        self.assertEqual(item,original)
        for changed in [dict(state='terminated'),dict(state='excluded-factor'),dict(nativeCurrency='CHF'),
                        dict(brokerVenueEvidence={'venue':'Different venue'}),dict(isin=None)]:
            self.assertIsNone(audit.broker_display_quote(dict(item,**changed),NOW))
        for key,value in [('Brief','12,99'),('Geld','0'),('Anzeigezeit','13/10/2026 25:04'),
                          ('Währung',None),('Handelsplatz',None)]:
            invalid = deepcopy(item)
            invalid['handsetObservation']['fields'][key] = value
            self.assertIsNone(audit.broker_display_quote(invalid,NOW))
        for key,value in [('quoteQuality',{'code':'EXTREME_DISPLAY_SPREAD'}),
                          ('code','INVALID_QUOTES'),('tradeApproved',True),
                          ('sourceTime',iso(NOW)),('observedAt',iso(NOW+1)),
                          ('receivedAt',iso(NOW-86_400_001))]:
            invalid = deepcopy(item)
            invalid['handsetObservation'][key] = value
            self.assertIsNone(audit.broker_display_quote(invalid,NOW))

    def test_optional_handset_timeout_leaves_price_study_transaction_usable(self):
        from contextlib import contextmanager
        from unittest.mock import patch

        class Db:
            failed = False

            def execute(self, sql):
                if self.failed:
                    raise RuntimeError("transaction aborted")
                self.row = (feed(),) if "bob_paper_products" in sql else ({
                    "lastCheckedAt": iso(NOW), "listUploadedAt": GEN, "items": [],
                },)
                return self

            def fetchone(self):
                return self.row

            @contextmanager
            def transaction(self):
                try:
                    yield
                except Exception:
                    self.failed = False
                    raise

        def cancel(db, *args):
            db.failed = True
            raise TimeoutError("optional handset query canceled")

        def price_study(db, isins):
            db.execute("SELECT 1")
            return {"completed": True}

        with patch("android_observations.research_summary", side_effect=cancel), \
             patch("product_list_study.summaries", side_effect=price_study):
            report = audit.read(Db(), NOW)
        self.assertTrue(report["handsetResearchUnavailable"])
        self.assertEqual(report["priceStudy"], {"completed": True})

    def test_old_audit_read_removes_only_venue_research_barrier_and_keeps_clocks(self):
        from copy import deepcopy
        active='DE000FG8NHQ3'
        old={'status':'ok','lastCheckedAt':iso(NOW),'listUploadedAt':GEN,
             'incomplete':1,'needsHelp':1,'excluded':0,'readOnly':True,
             'items':[dict(isin=active,state='incomplete',missing=['venue'],
                           messages=[audit.CODES['venue']],consecutiveChecks=4,
                           missingChecks={'venue':4},missingSince={'venue':iso(NOW-300000)},
                           needsKiHelp=True,tradeApproved=False,degiroVerified=False,
                           sourceStatusEvidence={'issuerVerified':True},
                           brokerVenueStatus={'required':True,'current':False,
                                              'state':'missing'},
                           venueAction='DEGIRO-Handelsplatznachweis per Screenshot hochladen',
                           quoteSourceAt=iso(NOW-5000),leverageSourceAt=iso(NOW-4500),
                           source='SG · official saved original')]}
        frozen=deepcopy(old)
        view=audit.research_compatibility_view(old,NOW)
        row=view['items'][0]
        self.assertEqual(row['missing'],[])
        self.assertEqual(row['state'],'issuer-evidence-complete')
        self.assertFalse(row['brokerVenueStatus']['required'])
        self.assertFalse(row['brokerVenueStatus']['executionVerified'])
        self.assertIsNone(row['venueAction'])
        self.assertTrue(old['items'][0]['brokerVenueStatus']['required'])
        self.assertEqual(row['quoteSourceAt'],iso(NOW-5000))
        self.assertEqual(row['leverageSourceAt'],iso(NOW-4500))
        self.assertEqual(view['lastCheckedAt'],iso(NOW))
        self.assertEqual(view['incomplete'],0)
        self.assertEqual(view['needsHelp'],0)
        self.assertFalse(row['tradeApproved'])
        self.assertFalse(row['degiroVerified'])
        self.assertEqual(old,frozen)  # Original audit remains unchanged

    def test_old_factor_projection_cannot_forge_product_quote_or_refresh_report(self):
        factor='DE000PU0D101'
        old={'status':'ok','lastCheckedAt':iso(NOW),'listUploadedAt':GEN,
             'total':1,'incomplete':1,'needsHelp':1,'excluded':0,
             'items':[dict(isin=factor,state='incomplete',
                           missing=['list-identity','quote','ko','ko-time'],
                           quoteSourceAt=None,needsKiHelp=True,tradeApproved=False)]}
        fresh=audit.research_compatibility_view(old,NOW)
        row=fresh['items'][0]
        self.assertEqual(row['state'],'excluded-factor')
        self.assertEqual(row['missing'],['factor'])
        self.assertEqual(row['identityEvidence'],'public-issuer-factor-exclusion')
        self.assertEqual(fresh['excluded'],1)
        self.assertEqual(fresh['incomplete'],0)
        self.assertFalse(row['sourceStatusEvidence']['issuerVerified'])
        self.assertIsNone(row['quoteSourceAt'])
        self.assertFalse(row['tradeApproved'])
        self.assertFalse(row['degiroVerified'])
        self.assertEqual(fresh['lastCheckedAt'],iso(NOW))
        self.assertEqual(old['items'][0]['state'],'incomplete')
        self.assertEqual(old['items'][0]['missing'],
                         ['list-identity','quote','ko','ko-time'])
        stale=audit.research_compatibility_view({**old,'status':'stale',
                                                  'incomplete':None,'needsHelp':None},
                                                 NOW+audit.REPORT_MAX_MS+100)
        self.assertEqual(stale['status'],'stale')
        self.assertIsNone(stale['incomplete'])
        self.assertIsNone(stale['needsHelp'])
        self.assertEqual(stale['lastCheckedAt'],iso(NOW))

    def test_all_sources_and_native_chart_survive_reporting(self):
        q=provider()
        q['chartEvidence']=dict(bid=6,ask=6.02,currency='EUR',pointAt=iso(NOW-80000))
        q['nativeChartEvidence']=dict(bid=7,ask=7.02,currency='CHF',pointAt=iso(NOW-1000))
        for key,source in [('secondaryQuote','comdirect'),('thirdQuote','Swissquote')]:
            q[key]=dict(isin=ISIN,bid=7,ask=7.02,currency='CHF',source=source,
                        bidAt=iso(NOW-1000),askAt=iso(NOW-1000),venue='Swiss DOTS')
        rows=audit.examine(feed()['products'][0],q,NOW)['sourceObservations']
        self.assertEqual(len(rows),4)
        self.assertEqual(rows[-1]['source'],'Swissquote')
        self.assertEqual(rows[1]['currency'],'CHF')
        self.assertEqual(rows[1]['bidAt'],iso(NOW-1000))
        self.assertTrue(all(not row['degiroExecutable'] for row in rows))

    def test_changing_clock_does_not_clear_persistent_quote_problem(self):
        report = None
        for index in range(4):
            q = provider()
            q['found'] = False
            if index % 2:
                q.pop('leverageAt')
            report = audit.build(feed(), {ISIN:q}, NOW, report)
        self.assertIn('product-quote-evidence-missing', audit.public_help_codes(report))
        self.assertNotIn('product-leverage-clock-missing', audit.public_help_codes(report))
        self.assertEqual(report['items'][0]['missingChecks']['quote'], 4)
        # A genuinely recovered quote clears, even while another fault remains.
        q = provider(); q.pop('leverageAt')
        healed = audit.build(feed(), {ISIN:q}, NOW, report)
        self.assertNotIn('product-quote-evidence-missing', audit.public_help_codes(healed))
        self.assertFalse(healed['items'][0]['tradeApproved'])

    def test_sunday_retains_friday_issuer_hebel_as_explicitly_historical(self):
        from datetime import timedelta
        friday_at = datetime(2026, 10, 30, 12, tzinfo=ZoneInfo('Europe/Zurich')).timestamp()*1000
        later = friday_at + 2*24*3600*1000
        friday = audit.build(feed(), {ISIN: provider(friday_at)}, friday_at)
        self.assertIsNone(friday['items'][0]['leverageReference'])
        sunday = audit.build(feed(), {ISIN: {}}, later, friday)
        item = sunday['items'][0]
        reference = item['leverageReference']
        self.assertEqual(reference['kind'], 'historical-issuer-leverage')
        self.assertEqual(reference['value'], 18.4)
        self.assertEqual(reference['at'], iso(friday_at-3000))
        self.assertFalse(reference['current'])
        self.assertTrue(reference['researchOnly'])
        self.assertFalse(reference['tradeApproved'])
        self.assertIn('leverage-time', item['missing'])
        self.assertFalse(item['tradeApproved'])
        self.assertIsNone(item['leverageSourceAt'])
        self.assertIn('Wochenende', sunday['marketContext'])
        repeated = audit.build(feed(), {ISIN: {}}, later + 3600000, sunday)
        self.assertEqual(repeated['items'][0]['leverageReference']['at'], reference['at'])
        # New product generation never silently inherits yesterday's proof.
        altered = feed()
        altered['listUploadedAt']='2026-10-14T07:00:00+00:00'
        self.assertIsNone(audit.build(altered, {ISIN: {}}, later, sunday)['items'][0]['leverageReference'])
        self.assertIsNone(audit.build(feed(), {ISIN: {}}, friday_at+5*24*3600*1000,
                                       friday)['items'][0]['leverageReference'])

    def test_sunday_keeps_prior_calculated_hebel_as_research_only(self):
        from leverage_backup import calculate
        friday_at = datetime(2026, 10, 30, 12, tzinfo=ZoneInfo('Europe/Zurich')).timestamp()*1000
        friday_quote=provider(friday_at)
        friday_quote['leverageEstimated']=True
        friday_quote['metadata']['simpleNonQuantoTurbo']=True
        at=iso(friday_at-3000)
        basis=dict(price=4000,at=at,underlying='XAU/USD',source='Gold')
        fx=dict(result='success',base='USD',rates={'EUR':.9},data_updated_at=at,
                effective_at={'EUR':at},source='live',sources={'EUR':'live'},
                market_session='open')
        friday_quote['leverageCalculation']=calculate(friday_quote,basis,fx,
             datetime.fromtimestamp(friday_at/1000,ZoneInfo('UTC')))
        before=audit.build(feed(),{ISIN:friday_quote},friday_at)
        self.assertEqual(before['items'][0]['timeEvidence']['leverageBasis'],'calculated-input-times')
        weekend=audit.build(feed(),{ISIN:{}},friday_at+2*24*3600*1000,before)
        ref=weekend['items'][0]['leverageReference']
        self.assertEqual(ref['kind'],'historical-calculated-gearing')
        self.assertEqual(ref['value'],friday_quote['leverageCalculation']['value'])
        self.assertIn('leverage-time',weekend['items'][0]['missing'])
        self.assertFalse(ref['current'])
        self.assertFalse(weekend['items'][0]['tradeApproved'])
        ended=provider(friday_at)
        ended['metadata']['status']=2
        self.assertIsNone(audit.build(feed(),{ISIN:ended},NOW+2*24*3600*1000,
                                     before)['items'][0]['leverageReference'])

    def test_recent_matching_issuer_leverage_survives_one_fallback_cycle(self):
        report = audit.build(feed(), {ISIN:provider()}, NOW)
        original_at = report["items"][0]["leverageSourceAt"]
        self.assertEqual(report["items"][0]["issuerLeverageObservation"]["at"], original_at)

        fallback = provider(NOW+60_000)
        fallback.pop("leverageAt")
        fallback["source"] = "comdirect · BNP LiveTrading"
        retained = audit.build(feed(), {ISIN:fallback}, NOW+60_000, report)
        item = retained["items"][0]
        self.assertNotIn("leverage-time", item["missing"])
        self.assertEqual(item["leverageSourceAt"], original_at)
        self.assertEqual(item['timeEvidence']['leverageBasis'], 'original-issuer-time')
        self.assertNotIn('leverage-time', item['timeEvidence']['missing'])
        self.assertFalse(item["tradeApproved"])

        changed = dict(fallback, leverage=19.0)
        self.assertIn("leverage-time", audit.build(
            feed(), {ISIN:changed}, NOW+60_000, report)["items"][0]["missing"])
        expired = provider(NOW+91_000)
        expired.pop("leverageAt")
        self.assertIn("leverage-time", audit.build(
            feed(), {ISIN:expired}, NOW+91_000, report)["items"][0]["missing"])

    def test_legacy_escalation_survives_changed_missing_fields(self):
        q = provider(); q['found'] = False
        report = audit.build(feed(), {ISIN:q}, NOW)
        report['items'][0].pop('missingChecks')
        report['items'][0]['consecutiveChecks'] = 3
        q.pop('leverageAt')
        report = audit.build(feed(), {ISIN:q}, NOW, report)
        self.assertIn('product-quote-evidence-missing', audit.public_help_codes(report))
        self.assertNotIn('product-leverage-clock-missing', audit.public_help_codes(report))

    def test_direct_sg_maturity_condition_is_recognized(self):
        q=provider()
        q['metadata'].pop('maturity')
        q['conditions']={'maturity':dict(value='Open End', conditionVerified=True,
            source='https://www.sg-zertifikate.de/product', reviewedAt=iso(NOW))}
        self.assertNotIn('maturity',audit.examine(feed()['products'][0],q,NOW)['missing'])
        for change in ({'source':None},{'conditionVerified':False},{'value':''},
                       {'revoked':True},{'conflict':True},{'reviewedAt':iso(NOW-28800001)}):
            with self.subTest(change=change):
                import copy
                bad=copy.deepcopy(q);bad['conditions']['maturity'].update(change)
                self.assertIn('maturity',audit.examine(feed()['products'][0],bad,NOW)['missing'])
        q['productVerified']=False
        self.assertIn('maturity',audit.examine(feed()['products'][0],q,NOW)['missing'])

    def test_issuer_identity_automatically_matches_unconfirmed_list(self):
        p=feed()['products'][0];p.pop('isinConfirmed')
        item=audit.examine(p,provider(),NOW)
        self.assertNotIn('list-identity',item['missing'])
        self.assertEqual(item['identityEvidence'], 'source-matched')
        self.assertNotIn('identity',item['missing'])
        self.assertFalse(item['tradeApproved'])

    def test_current_exact_broker_listing_confirms_list_identity_only(self):
        import broker_venue_evidence
        product={"isin":ISIN,"productDirection":"SHORT","currency":"EUR"}
        listed_feed={"listOrigin":"degiro-screenshot","listUploadedAt":GEN,
                     "products":[product]}
        evidence=broker_venue_evidence.validate(dict(
            isin=ISIN,reviewed=True,venue="Societe Generale OTC",currency="EUR",
            observedMinute="2026-10-13T09:00",imageReference="exact-list-row"),
            listed_feed,datetime.fromtimestamp(NOW/1000,ZoneInfo("UTC")))
        product["brokerVenueEvidence"]=evidence
        item=audit.build(listed_feed,{ISIN:{"isin":ISIN,"productVerified":False}},NOW)["items"][0]
        self.assertNotIn("list-identity",item["missing"])
        self.assertIn("identity",item["missing"])
        self.assertEqual(item["identityEvidence"],"list-confirmed")
        self.assertFalse(item["tradeApproved"])

        wrong_generation=dict(evidence,listUploadedAt="2026-10-12T07:00:00+00:00")
        product["brokerVenueEvidence"]=wrong_generation
        wrong=audit.build(listed_feed,{ISIN:{"isin":ISIN,"productVerified":False}},NOW)["items"][0]
        self.assertIn("list-identity",wrong["missing"])

        product["brokerVenueEvidence"]=evidence
        expired=audit.build(listed_feed,{ISIN:{"isin":ISIN,"productVerified":False}},
                            NOW+13*3600_000)["items"][0]
        self.assertIn("list-identity",expired["missing"])

    def test_unknown_market_status_is_not_reported_as_closed(self):
        q=provider();q.pop('marketOpen')
        missing=audit.examine(feed()['products'][0],q,NOW)['missing']
        self.assertIn('market-status',missing)
        self.assertNotIn('market-closed',missing)
        q['marketOpen']=False
        self.assertIn('market-closed',audit.examine(feed()['products'][0],q,NOW)['missing'])

    def shared_quote(self):
        q=provider()
        q.pop("leverage");q.pop("leverageAt")
        q.update(found=False,isExecutableQuote=False)
        at=iso(NOW-1000)
        q["chartEvidence"]={"pointAt":at,"bid":6,"ask":6.02,"currency":"EUR"}
        q["issuerLeverageReference"]={"value":18.4,"dated":False,"eligible":False,
                                      "sourceAt":None,"sharedContextAt":at}
        q["sharedTimeContext"]={"at":at,"kind":"issuer-collection","isin":ISIN,
                                "fields":["Referenzhebel"]}
        q["sharedValueObservations"]={"Referenzhebel":{"value":18.4,"contextAt":at,"isin":ISIN}}
        return q

    def test_shared_leverage_agrees_with_cards_without_execution_approval(self):
        q=self.shared_quote()
        item=audit.examine(feed()["products"][0],q,NOW)
        self.assertNotIn("leverage",item["missing"])
        self.assertNotIn("leverage-time",item["missing"])
        self.assertIsNone(item["leverageSourceAt"])
        self.assertTrue(item["leverageObservation"]["current"])
        self.assertEqual(item['timeEvidence']['leverageBasis'], 'shared-issuer-observation')
        self.assertNotIn('leverage-time', item['timeEvidence']['missing'])
        self.assertIn("quote",item["missing"])
        self.assertFalse(item["tradeApproved"])
        self.assertFalse(item["degiroVerified"])
        stale=audit.examine(feed()["products"][0],q,NOW+300001)
        self.assertNotIn("leverage",stale["missing"])
        self.assertIn("leverage-time",stale["missing"])

    def test_current_shared_provider_observation_precedes_calculation(self):
        from unittest.mock import patch
        q=self.shared_quote()
        calculated=dict(value=20,at=iso(NOW-1000),current=True,kind='calculated-gearing')
        with patch('leverage_backup.current_evidence',return_value=calculated):
            row=audit.examine(feed()['products'][0],q,NOW)
        self.assertEqual(row['leverageObservation']['kind'],'shared-issuer-observation')
        self.assertEqual(row['leverageObservation']['value'],18.4)

    def test_chf_conversion_preserves_original_leverage_context(self):
        q=self.shared_quote()
        q['nativeChartEvidence']=dict(q['chartEvidence'], currency='CHF')
        q['chartEvidence']=dict(q['chartEvidence'], pointAt=iso(NOW-30000))
        item=audit.examine(feed()['products'][0],q,NOW)
        self.assertNotIn('leverage-time',item['missing'])
        self.assertFalse(item['tradeApproved'])
        q['nativeChartEvidence']['pointAt']=iso(NOW-5000)
        self.assertIn('leverage-time',audit.examine(feed()['products'][0],q,NOW)['missing'])

    def test_shared_leverage_rejects_mismatched_or_missing_evidence(self):
        cases=[("sharedTimeContext","isin","DE000FG309G0"),
               ("sharedTimeContext","fields",[]),
               ("sharedTimeContext","kind","retrieval"),
               ("issuerLeverageReference","value",None),
               ("issuerLeverageReference","sharedContextAt",iso(NOW)),
               ("issuerLeverageReference","sourceAt",iso(NOW-90001)),
               ("chartEvidence","pointAt",iso(NOW))]
        for group,key,value in cases:
            with self.subTest(group=group,key=key):
                q=self.shared_quote();q[group][key]=value
                item=audit.examine(feed()["products"][0],q,NOW)
                self.assertIn("leverage-time",item["missing"])
                self.assertIsNone(item["leverageObservation"])
                self.assertFalse(item["tradeApproved"])

    def test_complete_issuer_evidence_is_never_degiro_trade_approval(self):
        item=audit.examine(feed()["products"][0],provider(),NOW)
        self.assertEqual(item["missing"],[])
        self.assertEqual(item["state"],"issuer-evidence-complete")
        self.assertFalse(item["degiroVerified"])
        self.assertFalse(item["tradeApproved"])

    def test_synced_ten_row_list_restores_only_list_identity_in_readonly_view(self):
        # All identities originate in the same confirmed ten-product DEGIRO
        # original batch. Older audit projections may still say list-identity
        # missing for rows originally parsed from server OCR instead of app text.
        ids = [
            "DE000FB084D1", "DE000PU0D101", "DE000PJ74D83",
            "DE000FH0S6S7", "DE000PK778A1", "DE000FB1FU59",
            "DE000SX7PE74", "DE000PJ77NE7", "DE000FG0SGZ2",
            "DE000SJ4GZ72"
        ]
        self.assertTrue(all(audit.valid_isin(i) for i in ids))
        products=[dict(isin=i,productDirection="SHORT") for i in ids]
        original = dict(status="ok", lastCheckedAt=iso(NOW),
            listUploadedAt=GEN, incomplete=1, needsHelp=1, readOnly=True,
            items=[dict(isin="DE000FG0SGZ2",direction="LONG",
                state="incomplete",identityEvidence="missing",
                missing=["list-identity","identity","quote","quote-time"],
                messages=[audit.CODES[c] for c in
                    ["list-identity","identity","quote","quote-time"]],
                missingChecks={"list-identity":5,"identity":5,"quote":3},
                missingSince={"list-identity":iso(NOW-5000),"identity":iso(NOW-5000)},
                quoteSourceAt=None, leverageSourceAt=None,
                tradeApproved=False,degiroVerified=False)])
        from copy import deepcopy
        frozen=deepcopy(original)
        report=audit.research_compatibility_view(original,NOW,listed_products=products)
        row=report["items"][0]
        self.assertNotIn("list-identity",row["missing"])
        self.assertEqual(row["missing"],["identity","quote","quote-time"])
        self.assertEqual(row["identityEvidence"],"list-confirmed")
        self.assertNotIn("list-identity",row["missingChecks"])
        self.assertNotIn("list-identity",row["missingSince"])
        self.assertEqual(row["quoteSourceAt"],None)
        self.assertEqual(row["leverageSourceAt"],None)
        self.assertFalse(row["tradeApproved"])
        self.assertFalse(row["degiroVerified"])
        self.assertEqual(report["lastCheckedAt"],original["lastCheckedAt"])
        self.assertEqual(original,frozen)
        for invalid in [products[:9],products+[products[0]],
                        products[:9]+[dict(products[0])],
                        products[:9]+[dict(isin="NOT-ISIN")]]:
            result=audit.research_compatibility_view(original,NOW,listed_products=invalid)
            self.assertIn("list-identity",result["items"][0]["missing"],
                "Invalid/partial/duplicate sources cannot prove list identity")
        no_source=audit.research_compatibility_view(original,NOW)
        self.assertIn("list-identity",no_source["items"][0]["missing"])

    def test_constant_leverage_source_row_only_in_fresh_confirmed_list(self):
        # Exact current signed 10/10 source row: classification, not a quote.
        product = dict(isin="DE000PK778A1", name=(
            "BNP GOLD (COMEX) DEC. 26 Constant Leverage short R 1"),
            productDirection="SHORT", isinConfirmed=False)
        self.assertTrue(audit._confirmed_constant_leverage_label(product))
        raw = audit.examine(product, {}, NOW)
        self.assertNotEqual(raw["state"], "excluded-factor",
            "Standalone unproven text must not count as an original broker list")
        feed = dict(listOrigin="degiro-screenshot", listUploadedAt=GEN,
                    products=[product])
        row = audit.build(feed, {}, NOW)["items"][0]
        self.assertEqual(row["state"], "excluded-factor")
        self.assertEqual(row["missing"], ["factor"])
        self.assertEqual(row["identityEvidence"], "list-confirmed-factor-exclusion")
        self.assertFalse(row["sourceStatusEvidence"]["issuerVerified"])
        self.assertIsNone(row["sourceStatusEvidence"]["officialReference"])
        self.assertIsNone(row["quoteSourceAt"])
        self.assertIsNone(row["leverageSourceAt"])
        self.assertFalse(row["tradeApproved"])
        # Invalid ISIN is a classifier-negative, not a broker-list candidate;
        # never route a bad check digit into unrelated audit quote machinery.
        self.assertFalse(audit._confirmed_constant_leverage_label(
            dict(product, isin="DE000PK778A0")))
        for invalid in [
            dict(product, productDirection="LONG"),
            dict(product, name="BNP GOLD Knock Out Short"),
            dict(product, name="BNP GOLD (COMEX) DEC. 26 Constant Long")
        ]:
            self.assertFalse(audit._confirmed_constant_leverage_label(invalid))
            self.assertNotEqual(audit.build(
                dict(feed, products=[invalid]), {}, NOW)["items"][0]["state"],
                "excluded-factor")

    def test_constant_leverage_projection_requires_matching_current_list(self):
        factor = "DE000PK778A1"
        original = {"status":"ok", "lastCheckedAt":iso(NOW),
            "listUploadedAt":GEN, "total":1, "incomplete":1,
            "needsHelp":1, "excluded":0, "items":[{
                "isin":factor, "direction":"SHORT", "state":"incomplete",
                "missing":["list-identity", "quote", "ko"],
                "needsKiHelp":True, "quoteSourceAt":None,
                "tradeApproved":False}]}
        copied = __import__("copy").deepcopy(original)
        source = {"isin":factor, "productDirection":"SHORT",
            "name":"BNP GOLD (COMEX) DEC. 26 Constant Leverage short R 1"}
        unchanged = audit.research_compatibility_view(original, NOW)
        self.assertEqual(unchanged["items"][0]["state"], "incomplete")
        view = audit.research_compatibility_view(
            original, NOW, listed_products=[source])
        row = view["items"][0]
        self.assertEqual(row["state"], "excluded-factor")
        self.assertEqual(row["identityEvidence"], "list-confirmed-factor-exclusion")
        self.assertEqual(row["missing"], ["factor"])
        self.assertFalse(row["sourceStatusEvidence"]["issuerVerified"])
        self.assertFalse(row["tradeApproved"])
        self.assertEqual(view["excluded"], 1)
        self.assertEqual(view["incomplete"], 0)
        self.assertEqual(view["lastCheckedAt"], original["lastCheckedAt"])
        self.assertEqual(original, copied, "Projection may not mutate saved audit")
        self.assertEqual(audit.research_compatibility_view(original,NOW,
            listed_products=[dict(source,productDirection="LONG")])["items"][0]["state"],
            "incomplete")

    def test_official_bnp_factor_future_is_excluded_without_false_missing_quotes(self):
        item=audit.examine(dict(isin='DE000PU0D101',productDirection='LONG',
                                isinConfirmed=True),{},NOW)
        self.assertEqual(item['state'],'excluded-factor')
        self.assertEqual(item['missing'],['factor'])
        self.assertFalse(item['sourceStatusEvidence']['issuerVerified'])
        self.assertIn('bnpparibas.com',item['sourceStatusEvidence']['officialReference'])
        self.assertIsNone(item['quoteSourceAt'])
        self.assertFalse(item['tradeApproved'])
        self.assertFalse(item['degiroVerified'])

    def test_sg_swiss_dots_chf_is_not_degiro_quote(self):
        # Confirmed by official Swissquote platform and independent SG product
        # listing: DE000FG8NHQ3 is a CHF Swiss DOTS knock-out warrant.
        isin="DE000FG8NHQ3"
        product={"isin": isin, "productDirection": "SHORT", "isinConfirmed": True}
        quote=provider()
        quote.update(isin=isin,currency="CHF",found=True,
                     priceKind="observed-issuer",isExecutableQuote=True)
        quote["metadata"].update(currency="CHF",issuerExchangeCode="CBSW")
        result=audit.examine(product,quote,NOW)
        self.assertNotIn("venue",result["missing"])
        self.assertNotIn("underlying",result["missing"])
        self.assertEqual(result["issuerVenue"],"Swiss DOTS (CHF)")
        self.assertFalse(result["degiroVerified"])
        self.assertFalse(result["tradeApproved"])
        self.assertIsNone(result["venueAction"])
        self.assertFalse(result["brokerVenueStatus"]["required"])
        self.assertFalse(result["brokerVenueStatus"]["executionVerified"])
        # Only source-validated exact products may carry this conclusion.
        quote["productVerified"]=False
        self.assertNotIn("venue",audit.examine(product,quote,NOW)["missing"])
        # A separate SG Germany EUR product must not inherit Swiss DOTS.
        other=provider()
        other["metadata"]["issuerExchangeCode"]="CBDE"
        self.assertEqual(audit.examine(
            {"isin":ISIN,"productDirection":"SHORT","isinConfirmed":True},
            other,NOW)["missing"],[])

    def test_swiss_dots_not_counted_as_public_recoverable_timestamp_error(self):
        item={"isin":"DE000FG8NHQ3","needsKiHelp":True,
              "missing":["venue","underlying","quote","quote-time","leverage-time"]}
        report={"status":"ok","items":[item]}
        self.assertEqual(audit.public_help_codes(report),[])
        # The private Problem list still explains the venue conflict.
        self.assertIn("Swiss DOTS",audit.CODES["venue"])


        q=provider()
        q.pop("leverageAt")
        q["leverageCalculation"]={"available":True,"fresh":True,"value":18.4}
        item=audit.examine(feed()["products"][0],q,NOW)
        self.assertIn("leverage-time",item["missing"])
        self.assertIsNone(item["leverageSourceAt"])
        self.assertFalse(item["tradeApproved"])

    def test_bob_calculated_leverage_clock_is_not_original_issuer_time(self):
        q=provider()
        q.update(leverageEstimated=True, leverageSource="Bob · berechneter Hebel")
        item=audit.examine(feed()["products"][0], q, NOW)
        self.assertIn("leverage-time", item["missing"])
        self.assertIsNone(item["leverageSourceAt"])
        self.assertFalse(item["tradeApproved"])
        from unittest.mock import patch
        with patch("leverage_backup.current_evidence", return_value=dict(
                kind="calculated-gearing", value=18.4, current=True, at=iso(NOW-3000))):
            item=audit.examine(feed()["products"][0], q, NOW)
        self.assertNotIn("leverage-time", item["missing"])
        self.assertEqual(item["state"], "analysis-evidence-complete")
        self.assertFalse(item["tradeApproved"])
        self.assertEqual(item["leverageObservation"]["kind"], "calculated-gearing")
        self.assertEqual(item['timeEvidence']['leverageBasis'], 'calculated-input-times')
        self.assertIsNone(item["leverageSourceAt"])

    def test_real_calculation_closes_gap_until_inputs_expire(self):
        from leverage_backup import calculate
        q = provider()
        q.update(leverageEstimated=True)
        q['metadata']['simpleNonQuantoTurbo'] = True
        at = iso(NOW-3000)
        basis = dict(price=4000, at=at, underlying='XAU/USD', source='Gold')
        fx = dict(result='success', base='USD', rates={'EUR':.9},
                  data_updated_at=at, effective_at={'EUR':at}, source='live',
                  sources={'EUR':'live'}, market_session='open')
        q['leverageCalculation'] = calculate(q, basis, fx,
            datetime.fromtimestamp(NOW/1000, ZoneInfo('UTC')))
        item = audit.examine(feed()['products'][0], q, NOW)
        self.assertNotIn('leverage-time', item['missing'])
        self.assertEqual(item['state'], 'analysis-evidence-complete')
        self.assertIsNone(item['leverageSourceAt'])
        self.assertFalse(item['tradeApproved'])
        expired = audit.examine(feed()['products'][0], q, NOW+300001)
        self.assertIn('leverage-time', expired['missing'])
        q['leverageCalculation']['value'] *= 2
        self.assertIn('leverage-time', audit.examine(feed()['products'][0], q, NOW)['missing'])

    def test_chart_and_cached_prices_cannot_be_promoted(self):
        q=provider()
        q.update(found=False,priceKind="issuer-chart",isExecutableQuote=False)
        item=audit.examine(feed()["products"][0],q,NOW)
        self.assertIn("quote",item["missing"])
        q=provider()
        q["bidAt"]=iso(NOW-100000)
        item=audit.examine(feed()["products"][0],q,NOW)
        self.assertIn("quote-time",item["missing"])

    def test_read_only_multisource_keeps_original_quote_clocks(self):
        q = provider()
        q["chartEvidence"] = {"bid": 5.98, "ask": 6.01, "currency": "EUR",
                              "pointAt": iso(NOW-15000)}
        q["secondaryQuote"] = {"source": "Stuttgart · unabhängige Beobachtung",
                               "bid": 5.99, "ask": 6.03, "currency": "EUR",
                               "bidAt": iso(NOW-12000), "askAt": iso(NOW-10000)}
        item = audit.examine(feed()["products"][0], q, NOW)
        observations = item["sourceObservations"]
        self.assertEqual(len(observations), 3)
        self.assertTrue(all(x["researchOnly"] and not x["degiroExecutable"] for x in observations))
        self.assertTrue(all(x["current"] for x in observations))
        self.assertEqual(observations[1]["bidAt"], iso(NOW-15000))
        self.assertEqual(observations[1]["askAt"], iso(NOW-15000))
        self.assertFalse(item["tradeApproved"])
        self.assertFalse(item["degiroVerified"])

        # Fetch time and chart age must never manufacture original bid/ask times.
        q["secondaryQuote"].pop("askAt")
        q["chartEvidence"]["pointAt"] = iso(NOW-100000)
        item = audit.examine(feed()["products"][0], q, NOW)
        self.assertEqual(len(item["sourceObservations"]), 2)
        self.assertFalse(item["sourceObservations"][1]["current"])
        self.assertNotIn("researchLinks", {
            k:v for k,v in item.items() if k == "researchLinks" and v
        })
        self.assertFalse(item["tradeApproved"])

    def test_broker_execution_stays_unverified_after_independent_quote_agreement(self):
        q = provider()
        q["chartEvidence"] = {"bid": 6.0, "ask": 6.02,
                              "currency": "EUR", "pointAt": iso(NOW-4000)}
        q["secondaryQuote"] = {"isin": ISIN, "venue": "Stuttgart",
                               "source": "Zweiter autorisierter Anbieter",
                               "bid": 6.01, "ask": 6.03,
                               "currency": "EUR", "bidAt": iso(NOW-6000),
                               "askAt": iso(NOW-3500)}
        item = audit.examine(feed()["products"][0], q, NOW)
        check = item["marketCrossCheck"]
        self.assertTrue(check["checked"])
        self.assertEqual(check["status"], "price-comparable")
        self.assertLess(check["deviationPct"], 1)
        self.assertFalse(check["brokerConnected"])
        self.assertFalse(check["degiroExecutable"])
        self.assertFalse(item["tradeApproved"])
        self.assertFalse(item["degiroVerified"])
        self.assertEqual(item["state"], "issuer-evidence-complete")

    def test_cross_check_rejects_mismatched_identity_venue_source_currency_and_clocks(self):
        q = provider()
        q["secondaryQuote"] = {"isin": "DE000FC1CHB7", "venue": "Stuttgart",
                               "source": "Another provider", "bid": 6.01, "ask": 6.03,
                               "currency": "EUR", "bidAt": iso(NOW-3000),
                               "askAt": iso(NOW-2500)}
        check = audit.examine(feed()["products"][0], q, NOW)["marketCrossCheck"]
        self.assertFalse(check["checked"])
        self.assertIn("ISIN", " ".join(check["reasons"]))
        q["secondaryQuote"]["isin"] = ISIN
        q["secondaryQuote"].pop("venue")
        self.assertFalse(audit.examine(feed()["products"][0], q, NOW)["marketCrossCheck"]["checked"])
        q["secondaryQuote"]["venue"] = "Stuttgart"
        q["secondaryQuote"]["source"] = "SG"
        self.assertFalse(audit.examine(feed()["products"][0], q, NOW)["marketCrossCheck"]["checked"])
        q["secondaryQuote"]["source"] = "Independent"
        q["secondaryQuote"]["currency"] = "CHF"
        self.assertFalse(audit.examine(feed()["products"][0], q, NOW)["marketCrossCheck"]["checked"])
        q["secondaryQuote"]["currency"] = "EUR"
        q["secondaryQuote"]["bidAt"] = iso(NOW-50_000)
        self.assertFalse(audit.examine(feed()["products"][0], q, NOW)["marketCrossCheck"]["checked"])
        q["secondaryQuote"]["bidAt"] = iso(NOW-120_000)
        self.assertFalse(audit.examine(feed()["products"][0], q, NOW)["marketCrossCheck"]["checked"])

    def test_cross_check_outlier_and_no_reuse_of_unverified_identity(self):
        q = provider()
        q["secondaryQuote"] = {"isin": ISIN, "venue": "Stuttgart",
                               "source": "Zweiter Anbieter", "bid": 5.0,
                               "ask": 5.02, "currency": "EUR",
                               "bidAt": iso(NOW-2000), "askAt": iso(NOW-1800)}
        item = audit.examine(feed()["products"][0], q, NOW)
        self.assertEqual(item["marketCrossCheck"]["status"], "outlier")
        self.assertGreater(item["marketCrossCheck"]["deviationPct"], 1)
        self.assertFalse(item["tradeApproved"])
        q["productVerified"] = False
        blocked = audit.examine(feed()["products"][0], q, NOW)
        self.assertEqual(blocked["sourceObservations"], [])
        self.assertFalse(blocked["marketCrossCheck"]["checked"])
        self.assertIn("identity", blocked["missing"])

    def test_known_onvista_link_is_manual_only_and_no_quote(self):
        item = audit.examine({"isin": "DE000FG7N6Z2", "isinConfirmed": True,
                              "productDirection": "LONG"}, {}, NOW)
        self.assertEqual(len(item["researchLinks"]), 1)
        self.assertEqual(item["researchLinks"][0]["mode"], "manual-only")
        self.assertEqual(item["sourceObservations"], [])
        self.assertIn("quote", item["missing"])
        self.assertFalse(item["tradeApproved"])
        self.assertEqual(audit.examine(feed()["products"][0], {}, NOW)["researchLinks"], [])

    def test_stale_same_generation_audit_can_show_manual_links_readonly(self):
        # Main's static link map was updated after the saved weekend audit.
        # Its stale original and every market/issuer field remain untouched.
        from copy import deepcopy
        listed = [
            "DE000FB084D1", "DE000PU0D101", "DE000PJ74D83",
            "DE000FH0S6S7", "DE000PK778A1", "DE000FB1FU59",
            "DE000SX7PE74", "DE000PJ77NE7", "DE000FG0SGZ2",
            "DE000SJ4GZ72",
        ]
        list_products = [
            {"isin": isin, "productDirection": "LONG" if isin == "DE000SX7PE74" else "SHORT"}
            for isin in listed
        ]
        original = {
            "status": "stale", "lastCheckedAt": iso(NOW-3*3600000),
            "listUploadedAt": GEN,
            "readOnly": True, "degiroConnected": False,
            "items": [{
                "isin": "DE000SX7PE74", "direction": "LONG",
                "state": "incomplete", "missing": ["identity", "quote", "ko", "leverage"],
                "researchLinks": [], "quoteSourceAt": None, "leverageSourceAt": None,
                "tradeApproved": False, "degiroVerified": False,
            }],
        }
        frozen = deepcopy(original)
        result = audit.research_compatibility_view(original, NOW, list_products)
        row = result["items"][0]
        self.assertEqual(original, frozen)
        self.assertEqual(result["status"], "stale")
        self.assertEqual(result["lastCheckedAt"], frozen["lastCheckedAt"])
        self.assertEqual(row["researchLinks"], audit._research_links("DE000SX7PE74"))
        self.assertEqual(row["researchLinks"][0]["mode"], "manual-only")
        self.assertTrue(row["manualReferenceProjection"])
        self.assertEqual(row["missing"], frozen["items"][0]["missing"])
        self.assertIsNone(row["quoteSourceAt"])
        self.assertIsNone(row["leverageSourceAt"])
        self.assertFalse(row["tradeApproved"])
        self.assertFalse(row["degiroVerified"])
        # A 9-row partial list and mismatched direction are never enough.
        partial = audit.research_compatibility_view(original, NOW, list_products[:-1])
        self.assertEqual(partial, original)
        inverse = deepcopy(list_products)
        inverse[6]["productDirection"] = "SHORT"
        self.assertEqual(audit.research_compatibility_view(original, NOW, inverse), original)

    def test_two_more_sg_gold_onvista_manual_links_do_not_promote_product_proof(self):
        # Exact WKN and ISIN in the public onvista URL are only a manual
        # research shortcut; the page's relative 'heute' is no source clock.
        links = {
            "DE000FB084D1":
                "https://www.onvista.de/derivate/Knock-Outs/346082244-FB084D-DE000FB084D1",
            "DE000FB1FU59":
                "https://www.onvista.de/derivate/Knock-Outs/346690684-FB1FU5-DE000FB1FU59",
        }
        for isin, url in links.items():
            with self.subTest(isin=isin):
                item = audit.examine({"isin": isin, "isinConfirmed": True,
                                      "productDirection": "SHORT"}, {}, NOW)
                self.assertEqual(item["researchLinks"][0]["url"], url)
                self.assertEqual(item["researchLinks"][0]["mode"], "manual-only")
                self.assertEqual(item["sourceObservations"], [])
                self.assertEqual(item["state"], "incomplete")
                for proof in ("quote", "leverage", "ko", "ko-time"):
                    self.assertIn(proof, item["missing"])
                self.assertFalse(item["degiroVerified"])
                self.assertFalse(item["tradeApproved"])
        self.assertEqual(audit._research_links("DE000FH0S6S7"), [])
        self.assertEqual(audit._research_links("DE000FG0SGZ2"), [])

    def test_sg_sx7pe74_onvista_manual_reference_never_imports_quotes_or_ko(self):
        # The public onvista product link is for owner-opened comparison only.
        # An index with 'heute' quotes or an underlying below the barrier
        # must not turn into an issuer-confirmed KO or executable price.
        isin='DE000SX7PE74'
        manual=audit._research_links(isin)
        self.assertEqual(len(manual),1)
        self.assertEqual(manual[0]['mode'],'manual-only')
        self.assertEqual(manual[0]['url'],
             'https://www.onvista.de/derivate/Knock-Outs/295895658-SX7PE7-DE000SX7PE74')
        self.assertIn('schriftliche',manual[0]['note'])
        item=audit.examine({'isin':isin,'isinConfirmed':True,
                            'productDirection':'LONG'}, {}, NOW)
        self.assertEqual(item['researchLinks'],manual)
        self.assertEqual(item['state'],'incomplete')
        self.assertIn('quote',item['missing'])
        self.assertIn('leverage',item['missing'])
        self.assertFalse(item['tradeApproved'])
        self.assertEqual(item['sourceObservations'],[])
        self.assertIsNone(item['sourceStatusEvidence']['terminalKind'])
        # Other non-mapped products remain link-free. The two newly
        # explicitly mapped SG products have their own manual-only test.
        for other in ('DE000PJ74D83','DE000PJ77NE7','DE000FH0S6S7'):
            self.assertEqual(audit._research_links(other),[])

    def test_ko_requires_specific_evidence_not_just_recent_receipt(self):
        q=provider()
        q["metadata"].pop("termsFixed")
        self.assertIn("ko-time",audit.examine(feed()["products"][0],q,NOW)["missing"])
        q["metadata"].update(termsDated=True,termsDate="2026-10-12")
        self.assertIn("ko-time",audit.examine(feed()["products"][0],q,NOW)["missing"])
        q["metadata"]["termsDate"]="2026-10-13"
        self.assertNotIn("ko-time",audit.examine(feed()["products"][0],q,NOW)["missing"])
        q["checkedAt"]=iso(NOW-9*3600000)
        self.assertIn("ko-time",audit.examine(feed()["products"][0],q,NOW)["missing"])

    def test_factor_future_wrong_direction_and_invalid_identity_block(self):
        for field,value,code in (("type","FACTOR","factor"),
                                 ("underlyingType","FUTURE","future"),
                                 ("direction","LONG","direction")):
            q=provider()
            q["metadata"][field]=value
            self.assertIn(code,audit.examine(feed()["products"][0],q,NOW)["missing"])
        q=provider()
        q["isin"]="DE000FC1CHB7"
        self.assertIn("identity",audit.examine(feed()["products"][0],q,NOW)["missing"])

    def test_verified_factor_does_not_request_missing_live_times_or_fake_recovery(self):
        old=audit.build(feed(), {ISIN:{}}, NOW)
        for key in ('type','productType'):
            q=dict(isin=ISIN,productVerified=True,found=False,eligible=False,
                   metadata={key:'FACTOR','status':1,'underlyingType':'FUTURE'})
            report=old
            for n in range(4):report=audit.build(feed(), {ISIN:q}, NOW+n*1000, report)
            item=report['items'][0]
            self.assertEqual(item['state'],'excluded-factor')
            self.assertEqual(item['missing'],['factor'])
            self.assertEqual(item['timeEvidence']['missing'],[])
            self.assertFalse(item['needsKiHelp']);self.assertFalse(item['tradeApproved'])
            self.assertEqual(item['missingChecks'],{})
            self.assertEqual(item['recoveredFields'],[])
            self.assertEqual(report['excluded'],1);self.assertEqual(report['incomplete'],0)
            self.assertEqual(audit.public_help_codes(report),[])
            for bad in (dict(q,productVerified=False),dict(q,isin='DE000FC1CHB7')):
                self.assertNotEqual(audit.examine(feed()['products'][0],bad,NOW)['state'],'excluded-factor')

    def test_emitter_terminal_bitmask_blocks(self):
        q=provider()
        q["metadata"]["status"]=9  # SG active bit together with terminal bit
        self.assertIn("terminated",audit.examine(feed()["products"][0],q,NOW)["missing"])

    def test_terminal_issuer_proof_survives_source_outage_in_same_list(self):
        original=provider()
        original["metadata"].update(status=2,sgStatus=8)
        original.update(found=False,marketOpen=False,leverage=None,leverageAt=None,
                        quoteFailureCode=None)
        first=audit.build(feed(),{ISIN:original},NOW)
        self.assertEqual(first["terminated"],1)
        proof=first["items"][0]["sourceStatusEvidence"]
        self.assertTrue(proof["issuerVerified"])
        self.assertEqual(proof["issuerRawStatus"],8)
        missing=dict(isin=ISIN,productVerified=False,found=False,
                     quoteFailureCode="SG_SOURCE_UNAVAILABLE")
        second=audit.build(feed(),{ISIN:missing},NOW+30000,first)
        item=second["items"][0]
        self.assertEqual(second["terminated"],1)
        self.assertEqual(second["incomplete"],0)
        self.assertEqual(second["needsHelp"],0)
        self.assertEqual(item["missing"],["terminated"])
        self.assertEqual(item["state"],"terminated")
        self.assertTrue(item["sourceStatusEvidence"]["carriedForward"])
        self.assertFalse(item["sourceStatusEvidence"]["currentIssuerAvailable"])
        self.assertEqual(item['timeEvidence'], dict(missing=[], leverageBasis='unavailable', terms={}))
        self.assertEqual(item["sourceStatusEvidence"]["issuerRawStatus"],8)
        self.assertIsNone(item["quoteSourceAt"])
        self.assertIsNone(item["leverageSourceAt"])
        self.assertFalse(item["tradeApproved"])
        self.assertIn("neuer Abruf derzeit nicht verfügbar",item["messages"][0])
        third=audit.build(feed(),{ISIN:missing},NOW+60000,second)
        self.assertEqual(third["items"][0]["missing"],["terminated"])
        # A new day/list generation cannot inherit the old proof.
        revised=dict(feed(),listUploadedAt="2026-10-14T07:00:00+00:00")
        new=audit.build(revised,{ISIN:missing},NOW+60000,third)
        self.assertEqual(new["terminated"],0)
        self.assertEqual(new["incomplete"],1)
        # Confirmed active issuer status is never overridden by the old proof.
        restored=provider(NOW+60000)
        active=audit.build(feed(),{ISIN:restored},NOW+60000,third)
        self.assertEqual(active["terminated"],0)
        self.assertFalse(active["items"][0]["tradeApproved"])

    def test_terminal_carry_requires_original_raw_issuer_terminal_status(self):
        original=provider()
        original["metadata"]["status"]=2
        first=audit.build(feed(),{ISIN:original},NOW)
        second=audit.build(feed(),{ISIN:{"isin":ISIN,"productVerified":False}},
                           NOW+30000,first)
        self.assertEqual(second["terminated"],0)
        self.assertNotIn("carriedForward",second["items"][0]["sourceStatusEvidence"])
        first["items"][0]["sourceStatusEvidence"]["issuerRawStatus"]=8
        first["items"][0]["sourceStatusEvidence"]["issuerVerified"]=False
        second=audit.build(feed(),{ISIN:{"isin":ISIN,"productVerified":False}},
                           NOW+30000,first)
        self.assertEqual(second["terminated"],0)

    def test_verified_ended_product_is_not_a_repair_incident(self):
        q = provider()
        q['metadata']['status'] = 9
        q.update(found=False, marketOpen=False, leverage=None, leverageAt=None)
        report = None
        for _ in range(4):
            report = audit.build(feed(), {ISIN: q}, NOW, report)
        self.assertEqual(report['terminated'], 1)
        self.assertEqual(report['incomplete'], 0)
        self.assertEqual(report['needsHelp'], 0)
        self.assertEqual(report['items'][0]['state'], 'terminated')
        self.assertFalse(report['items'][0]['tradeApproved'])
        self.assertEqual(audit.public_help_codes(report), [])
        # A different product or an unknown status cannot hide missing proof.
        for change in ('identity', 'unknown-status'):
            bad = provider()
            bad['metadata']['status'] = 9 if change == 'identity' else 0
            if change == 'identity':
                bad['isin'] = 'DE000FC1CHB7'
            self.assertNotEqual(audit.examine(feed()['products'][0], bad, NOW)['state'], 'terminated')

    def test_comdirect_inactive_is_explicit_conflict_not_issuer_termination(self):
        q = provider()
        q.update(found=False, marketOpen=None, bid=None, ask=None,
                 leverage=None, leverageAt=None)
        q["comdirectFieldsBackup"] = dict(
            isin=ISIN, state="inactive", inactive=True,
            source="https://www.comdirect.de/inf/zertifikate/"+ISIN,
            checkedAt=iso(NOW))
        item = audit.examine(feed()["products"][0], q, NOW)
        self.assertEqual(item["state"], "incomplete")
        self.assertEqual(item["missing"], ["source-status-conflict"])
        self.assertIsNone(item["dataQuoteSource"])
        self.assertIsNone(item["quoteSourceAt"])
        self.assertFalse(item["sourceStatusEvidence"]["issuerTerminal"])
        self.assertTrue(item["sourceStatusEvidence"]["secondaryInactive"])
        self.assertIn("Quellenkonflikt", item["messages"][0])
        self.assertFalse(item["tradeApproved"])
        # A stale or wrong-product secondary flag must not be promoted.
        for invalid in (dict(isin="DE000FG14AV8"), dict(inactive=False),
                        dict(state="unavailable")):
            bad = dict(q)
            bad["comdirectFieldsBackup"] = dict(q["comdirectFieldsBackup"], **invalid)
            self.assertNotIn("source-status-conflict",
                             audit.examine(feed()["products"][0], bad, NOW)["missing"])

    def test_issuer_confirmed_terminal_has_one_block_without_fake_quote_gaps(self):
        q = provider()
        q["metadata"]["status"] = 2
        q.update(found=False, marketOpen=False, bid=None, ask=None,
                 leverage=None, leverageAt=None)
        q["comdirectFieldsBackup"] = dict(isin=ISIN, state="inactive", inactive=True)
        row = audit.examine(feed()["products"][0], q, NOW)
        self.assertEqual(row["state"], "terminated")
        self.assertEqual(row["missing"], ["terminated"])
        self.assertTrue(row["sourceStatusEvidence"]["issuerTerminal"])
        self.assertFalse(row["sourceStatusEvidence"]["secondaryInactive"])
        self.assertFalse(row["tradeApproved"])

    def test_weekend_read_projects_only_exact_bnp_terminal_proofs_without_mutation(self):
        from copy import deepcopy
        from unittest.mock import patch
        when = datetime(2026,11,22,9,0,tzinfo=ZoneInfo("Europe/Zurich")).timestamp()*1000
        ids = ['DE000FB084D1','DE000PU0D101','DE000PJ74D83','DE000FH0S6S7',
               'DE000PK778A1','DE000FB1FU59','DE000SX7PE74','DE000PJ77NE7',
               'DE000FG0SGZ2','DE000SJ4GZ72']
        source = [dict(isin=isin,productDirection=('LONG' if isin in
                 ('DE000PJ74D83','DE000PJ77NE7','DE000SX7PE74') else 'SHORT'))
                 for isin in ids]
        old = datetime(2026,11,22,5,23,tzinfo=ZoneInfo("Europe/Zurich")).isoformat()
        rows = [dict(isin=isin,direction='LONG',state='incomplete',
                     missing=['quote','quote-time','leverage'],
                     sourceStatusEvidence={'issuerVerified':False},
                     quoteSourceAt=None,tradeApproved=False)
                for isin in ['DE000PJ74D83','DE000PJ77NE7','DE000SX7PE74']]
        stored = dict(status='ok',listUploadedAt='generation-X',lastCheckedAt=old,
                      incomplete=3,terminated=0,items=rows)
        frozen = deepcopy(stored)
        view = audit.research_compatibility_view(stored,when,source)
        by_id = {i['isin']:i for i in view['items']}
        for isin in ('DE000PJ74D83','DE000PJ77NE7'):
            row = by_id[isin]
            self.assertEqual(row['state'],'terminated')
            self.assertEqual(row['missing'],['terminated'])
            self.assertTrue(row['readOnlyTerminalProjection'])
            self.assertEqual(row['originalAuditCheckedAt'],old)
            self.assertEqual(row['sourceStatusEvidence']['terminalKind'],'knocked_out')
            self.assertEqual(row['sourceStatusEvidence']['terminalDate'],'2026-11-19')
            self.assertIsNone(row['quoteSourceAt'])
            self.assertIsNone(row['leverageSourceAt'])
            self.assertFalse(row['tradeApproved'])
        # The unchanged historical SG terms are still incomplete. A
        # separately labeled manual reference is now the sole allowed
        # addition to this same-generation stale read projection.
        sg=by_id['DE000SX7PE74']
        self.assertEqual({k:v for k,v in sg.items()
                          if k not in ('researchLinks','manualReferenceProjection')},rows[2])
        self.assertEqual(sg['researchLinks'],audit._research_links('DE000SX7PE74'))
        self.assertTrue(sg['manualReferenceProjection'])
        self.assertEqual(view['terminated'],2)
        self.assertEqual(view['incomplete'],1)
        self.assertEqual(view['lastCheckedAt'],old)
        self.assertEqual(stored,frozen)
        # Do not project an unverified list or a contradictory newer issuer.
        partial = audit.research_compatibility_view(stored,when,source[:9])
        self.assertEqual(partial,stored)
        conflicting = deepcopy(stored)
        conflicting['items'][0]['sourceStatusEvidence']={
            'issuerVerified':True,'issuerStatus':1}
        original_conflicting = deepcopy(conflicting)
        conflict_view = audit.research_compatibility_view(conflicting,when,source)
        self.assertEqual(conflict_view['items'][0],conflicting['items'][0])
        self.assertEqual(conflicting,original_conflicting)
        wrong_side = deepcopy(source)
        wrong_side[2]['productDirection']='SHORT'
        unmatched = audit.research_compatibility_view(stored,when,wrong_side)
        self.assertEqual(unmatched['items'][0],rows[0])
        # The read API still marks the entire old market report stale, but
        # immutable issuer KO evidence remains visible in its product rows.
        feed={'listOrigin':'degiro-screenshot','listUploadedAt':'generation-X',
              'products':source}
        class Db:
            def execute(self,sql,params=()):
                self.kind='audit' if 'FROM bob_degiro_product_audit' in sql else 'feed'
                return self
            def fetchone(self):
                return (deepcopy(stored if self.kind=='audit' else feed),)
        with patch('android_observations.research_summary',return_value={}):
            report = audit.read(Db(),when)
        self.assertEqual(report['status'],'stale')
        self.assertIsNone(report['incomplete'])
        self.assertEqual(report['lastCheckedAt'],old)
        self.assertEqual(report['terminated'],2)
        self.assertEqual({r['isin'] for r in report['items'] if r['state']=='terminated'},
                         {'DE000PJ74D83','DE000PJ77NE7'})
        self.assertEqual(stored,frozen)

    def test_issuer_confirmed_bnp_knockout_is_single_terminal_not_missing_prices(self):
        from public_product_terms import get_product
        asof = datetime(2026,11,22,8,0,tzinfo=ZoneInfo("Europe/Zurich")).timestamp()*1000
        expected = {'DE000PJ74D83': '2026-11-19',
                    'DE000PJ77NE7': '2026-11-19'}
        for isin, original_event_date in expected.items():
            with self.subTest(isin=isin):
                source = get_product(isin)
                product = dict(isin=isin,productDirection="LONG",isinConfirmed=True)
                row = audit.examine(product,source,asof)
                self.assertEqual(row['state'],'terminated')
                self.assertEqual(row['missing'],['terminated'])
                self.assertFalse(row['tradeApproved'])
                self.assertIsNone(row['quoteSourceAt'])
                self.assertIsNone(row['leverageSourceAt'])
                proof = row['sourceStatusEvidence']
                self.assertTrue(proof['issuerVerified'])
                self.assertTrue(proof['issuerTerminal'])
                self.assertEqual(proof['terminalKind'],'knocked_out')
                self.assertEqual(proof['terminalDate'],original_event_date)
                self.assertEqual(proof['terminalSourceUrl'],source['sourceUrl'])
                wrong = dict(source,terminalEvidence=dict(source['terminalEvidence'],
                    sourceUrl='https://example.invalid/not-issuer'))
                untrusted = audit.examine(product,wrong,asof)
                self.assertEqual(untrusted['state'],'terminated')
                self.assertIsNone(untrusted['sourceStatusEvidence']['terminalKind'])
                self.assertFalse(untrusted['tradeApproved'])

        # A naked ended/status bit is not an issuer-verified KO subtype.
        unknown = provider(asof)
        unknown["metadata"]["status"] = 2
        unknown.update(found=False,bid=None,ask=None)
        row = audit.examine(dict(isin=ISIN,productDirection='SHORT',isinConfirmed=True),
                            unknown,asof)
        self.assertEqual(row['state'],'terminated')
        self.assertIsNone(row['sourceStatusEvidence']['terminalKind'])

    def test_chf_quote_outage_keeps_source_reason_without_approval(self):
        q = provider()
        q.update(found=False, currency="CHF", marketOpen=None,
                 bid=None, ask=None, leverage=None, leverageAt=None)
        q["metadata"]["currency"] = "CHF"
        q["metadata"]["issuerExchangeCode"] = "CBSW"
        q["swissquoteBackup"] = dict(state="unavailable", reasonCode="HTTP_503")
        row = audit.examine(
            dict(feed()["products"][0], currency="CHF"), q, NOW)
        self.assertEqual(row["sourceStatusEvidence"]["swissquoteState"], "unavailable")
        self.assertEqual(row["sourceStatusEvidence"]["swissquoteReasonCode"], "HTTP_503")
        self.assertIn("quote", row["missing"])
        self.assertFalse(row["tradeApproved"])

    def test_unfinished_or_stale_audit_cannot_certify_recovery(self):
        for state in ('checking-new-list', 'waiting-for-screenshot', 'stale', 'unavailable'):
            self.assertIsNone(audit.public_help_codes({'status': state, 'items': []}))
        self.assertEqual(audit.public_help_codes({'status': 'ok', 'items': []}), [])

    def test_active_screenshot_generation_not_historic_research_seeds(self):
        self.assertEqual(audit.build({}, {}, NOW)["status"],"waiting-for-screenshot")
        self.assertEqual(audit.build({"products":[{"isin":ISIN}]},{},NOW)["total"],0)
        first=audit.build(feed(),{ISIN:provider()},NOW)
        self.assertEqual(first["total"],1)
        self.assertEqual(first["incomplete"],0)
        self.assertNotIn("degiroListed",first["items"][0])
        old=audit.build(feed(),{},NOW)
        second=audit.build(feed(),{},NOW+30000,old)
        third=audit.build(feed(),{},NOW+60000,second)
        self.assertEqual(third["needsHelp"],1)
        self.assertEqual(third["items"][0]["consecutiveChecks"],3)
        healed=audit.build(feed(),{ISIN:provider(NOW+90000)},NOW+90000,third)
        self.assertEqual(healed["needsHelp"],0)
        self.assertEqual(healed["incomplete"],0)
        revised={**feed(),"listUploadedAt":"2026-10-13T08:00:00+00:00"}
        fresh=audit.build(revised,{},NOW+90000,third)
        self.assertEqual(fresh["items"][0]["consecutiveChecks"],1)

    def test_expired_report_never_looks_current(self):
        class Conn:
            def __init__(self,report,stored):
                self.rows=[(report,),(stored,)]
            def execute(self,*args):
                return self
            def fetchone(self):
                return self.rows.pop(0)
        checked=audit.build(feed(),{ISIN:provider()},NOW)
        stale=audit.read(Conn(checked,feed()),NOW+audit.REPORT_MAX_MS+10)
        self.assertEqual(stale["status"],"stale")
        self.assertIsNone(stale["needsHelp"])
        other={**feed(),"listUploadedAt":"2026-10-13T08:00:00+00:00"}
        outdated=audit.read(Conn(checked,other),NOW)
        self.assertEqual(outdated["status"],"checking-new-list")
        self.assertEqual(outdated["items"],[])

    def test_historical_handset_overlay_never_changes_issuer_audit_or_ko_gates(self):
        report=audit.build(feed(),{ISIN:{}},NOW)
        raw={'listSource':'degiro-gold-search',
             'listUploadedAt':'2026-10-13T07:00:30+00:00',
             'receivedAt':iso(NOW),'appVersionCode':10397,
             'isins':[ISIN],
             'results':[{'isin':ISIN,'code':'COMPLETE',
                         'requestedFields':['Geld','Brief','Anzeigezeit','Hebel'],
                         'observation':{'observedAt':iso(NOW),
                             'fields':{'Geld':'6,00','Brief':'6,02',
                                       'Hebel':'18,4','Anzeigezeit':'12/10/2026 11:00'},
                             'missingFields':[]}}]}
        class ReaderDb:
            def execute(self,sql):
                if 'FROM bob_degiro_product_audit' in sql: self.row=(report,)
                elif 'FROM bob_paper_products' in sql: self.row=(feed(),)
                elif 'FROM bob_android_read_runs' in sql: self.rows=[(raw,)]
                else: raise AssertionError(sql)
                return self
            def fetchone(self):return self.row
            def fetchall(self):return self.rows
        # Stale issuer information may still show archived research, never a
        # purportedly fresh quote or a satisfied KO requirement.
        display=audit.read(ReaderDb(),NOW+audit.REPORT_MAX_MS+10)
        item=display['items'][0]
        self.assertEqual(display['status'],'stale')
        self.assertEqual(item['handsetObservation']['fields']['Hebel'],'18,4')
        self.assertTrue(item['handsetObservation']['researchOnly'])
        self.assertFalse(item['handsetObservation']['tradeApproved'])
        self.assertIsNone(item['handsetObservation']['sourceTime'])
        self.assertIn('leverage',item['missing'])
        self.assertFalse(item['tradeApproved'])
        self.assertIsNone(item['quoteSourceAt'])

    def test_private_routes_and_background_protection(self):
        from pathlib import Path
        scanner=Path("server.py").read_text(encoding="utf-8")
        push=Path("push_server.py").read_text(encoding="utf-8")
        sim=Path("paper_simulation.py").read_text(encoding="utf-8")
        self.assertIn('or path == "/api/degiro/audit"',scanner)
        self.assertIn('if path == "/api/degiro/audit":',scanner)
        self.assertIn('if path == "/product-audit":',push)
        self.assertIn('secrets.compare_digest(supplied, PUSH_SERVICE_TOKEN)',push)
        self.assertIn("degiro_product_audit.store(conn,evidence,quotes,now,**previous_audit)",sim)
        self.assertIn("SAVEPOINT bob_degiro_audit",sim)
        self.assertIn("ROLLBACK TO SAVEPOINT bob_degiro_audit",sim)
        self.assertNotIn('degiro_product_audit.read(conn)',scanner)

    def test_unchanged_audit_refreshes_only_small_database_clock(self):
        from unittest.mock import patch
        previous = audit.build(feed(), {ISIN: provider()}, NOW)

        class Db:
            def __init__(self): self.statements = []
            def execute(self, sql, params=()):
                self.statements.append((sql, params))
                return self

        db = Db()
        with patch('broker_venue_evidence.attach', return_value=feed()), \
             patch('product_repair_learning.install'):
            current = audit.store(
                db, feed(), {ISIN: provider()}, NOW+1000, previous=previous,
                previous_source_context={'auditFeedBinding': audit.feed_binding(feed())})
        self.assertTrue(any(sql.startswith(
            'UPDATE bob_degiro_product_audit SET checked_at=NOW()')
            for sql, _ in db.statements))
        self.assertFalse(any('INSERT INTO bob_degiro_product_audit' in sql
                             for sql, _ in db.statements))
        self.assertEqual(current['lastCheckedAt'],
                         datetime.fromtimestamp((NOW+1000)/1000,
                                                ZoneInfo('UTC')).isoformat())

    def test_database_clock_rehydrates_runtime_audit_fields(self):
        from datetime import timezone
        stored = audit.storage_report(audit.build(feed(), {ISIN: provider()}, NOW))
        checked = datetime.fromtimestamp((NOW+5000)/1000, timezone.utc)

        class Db:
            def execute(self, sql):
                self.row = (stored, checked)
                return self
            def fetchone(self): return self.row

        loaded = audit.load(Db(), NOW+120000)
        self.assertEqual(loaded['lastCheckedAt'], checked.isoformat())
        observation = loaded['items'][0]['sourceObservations'][0]
        self.assertEqual(observation['ageSeconds'], 125.0)
        self.assertFalse(observation['current'])
        self.assertEqual(
            loaded['items'][0]['brokerVenueStatus']['checkedAt'],
            checked.isoformat())

    def test_changed_audit_still_replaces_durable_payload(self):
        from unittest.mock import patch
        previous = audit.build(feed(), {ISIN: provider()}, NOW)
        changed = provider()
        changed['found'] = False

        class Db:
            def __init__(self): self.statements = []
            def execute(self, sql, params=()):
                self.statements.append((sql, params))
                return self

        db = Db()
        with patch('broker_venue_evidence.attach', return_value=feed()), \
             patch('product_repair_learning.install'):
            audit.store(db, feed(), {ISIN: changed}, NOW+1000,
                        previous=previous)
        self.assertTrue(any('INSERT INTO bob_degiro_product_audit' in sql
                            for sql, _ in db.statements))


if __name__=="__main__":
    unittest.main()
