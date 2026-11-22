import unittest
from unittest.mock import patch
from datetime import datetime, timezone
import public_product_terms as p
import product_quotes as q
import quote_runtime as runtime

ISIN='DE000FG5GUT0'
NOW=datetime(2026,10,3,18,tzinfo=timezone.utc)
PAGE='''<h2>WKN: FG5GUT ISIN: DE000FG5GUT0</h2>
Stammdaten Typ Hebel-Bull-Zertifi.. Knock Out 4.069,2502 USD Basispreis 4.069,2502 USD
Laufzeitende endlos Letzter Handelstag -- Bewert.-Tag -- Bez.-Verh. 10 : 1 Emittent Société Générale
Währung EUR Währungs­gesichert Nein Symbol -- ISIN DE000FG5GUT0 WKN FG5GUT Zielmarktkriterien Anzeigen
Kennzahlen Hebel -- Knock Out erreicht Nein
<table><tr><th>Basiswert</th><td><a href="/inf/rohstoffe/goldpreis-XC0009655157">Gold</a></td></tr></table>'''

class PublicTermsTests(unittest.TestCase):
    def setUp(self):
        with runtime._LOCK:
            runtime._READY.clear()
            runtime._PENDING.clear()

    def test_chart_is_analysis_only_and_keeps_original_clock(self):
        primary = dict(isin=ISIN, found=False, eligible=False, productVerified=True,
                       metadata=dict(status=1), chartEvidence=dict(bid=4.4, ask=4.5,
                       currency='EUR', pointAt='2026-10-07T09:35:00Z'))
        with patch.object(q, '_get_quote_primary', return_value=primary), patch('onvista_backup.apply_backup', side_effect=lambda value, isin: value):
            result = q.get_quote(ISIN)
        self.assertFalse(result['found'])
        self.assertFalse(result['eligible'])
        self.assertEqual(result['analysisQuote']['askAt'], primary['chartEvidence']['pointAt'])
        self.assertEqual(result['analysisQuote']['price'], 4.5)
        self.assertFalse(result['analysisQuote']['isExecutableQuote'])

    def test_exact_terms_without_invented_quote_clocks(self):
        r=p.parse_page(PAGE,ISIN,NOW)
        self.assertEqual(r['metadata']['ratio'],.1)
        self.assertEqual(r['metadata']['currency'],'EUR')
        self.assertEqual(r['conditions']['currency']['value'],'EUR')
        self.assertTrue(r['conditions']['currency']['conditionVerified'])
        self.assertEqual(r['metadata']['underlying'],'XAU/USD')
        self.assertEqual(r['metadata']['ko'],4069.2502)
        self.assertIsNone(r['observedTerms']['effectiveAt'])
        self.assertFalse(r['eligible']);self.assertNotIn('bidAt',r)
    def test_comdirect_eur_metadata_does_not_create_live_quote_or_trade_approval(self):
        import degiro_product_audit as audit
        result = p.parse_page(PAGE, ISIN, NOW)
        result['quoteFailureCode'] = 'SG_SOURCE_UNAVAILABLE'
        result['issuerResearch'] = {'sourceFailure': True, 'reason': 'HTTP 404'}
        product = {'isin': ISIN, 'isinConfirmed': True,
                   'productDirection': 'LONG', 'currency': 'EUR'}
        row = audit.examine(product, result, NOW.timestamp()*1000)
        self.assertEqual(row['nativeCurrency'], 'EUR')
        self.assertNotIn('currency', row['missing'])
        self.assertIn('quote', row['missing'])
        self.assertIn('quote-time', row['missing'])
        self.assertIn('leverage', row['missing'])
        self.assertIn('leverage-time', row['missing'])
        self.assertIn('market-status', row['missing'])
        self.assertIsNone(row['quoteSourceAt'])
        self.assertFalse(row['tradeApproved'])
        self.assertFalse(row['degiroVerified'])

    def test_identity_and_navigation_link_do_not_prove_underlying(self):
        for html in [PAGE.replace('WKN: FG5GUT','WKN: FG309G'),PAGE.replace('<th>Basiswert</th>','<th>Navigation</th>'),PAGE.replace('10 : 1','-- : 1'),PAGE.replace('Gold</a>','Silver</a>')]:
            with self.assertRaises(ValueError):p.parse_page(html,ISIN,NOW)
    def test_contract_month_and_exchange_required(self):
        html=PAGE.replace('<th>Basiswert</th>','<th>Navigation</th>')+' Strategie / Bemerkung Basiswert Gold Future 12/2026 (COMEX) USD Handelsplätze'
        r=p.parse_page(html,ISIN,NOW)
        self.assertEqual(r['metadata']['contract'],'GCZ26')
        self.assertNotIn('contract',r['conditions'])
        with self.assertRaises(ValueError):p.parse_page(html.replace('(COMEX)',''),ISIN,NOW)
    def test_terminal_evidence_survives_missing_page_and_never_calls_sources(self):
        with patch.object(p,'open_public_page') as network,patch.object(q,'get_issuer_quote') as issuer:
            r=q.get_quote('DE000FG7MTA6')
            network.assert_not_called();issuer.assert_not_called()
        self.assertEqual(r['metadata']['status'],2);self.assertFalse(r['eligible'])
    def test_verified_sg_knockouts_are_terminal_without_new_broker_or_quote_data(self):
        expected = {
            'DE000FD0S0G4': ('2026-10-30','14:06','/fd0s0g'),
            'DE000FA96FJ2': ('2026-10-30','13:42','/fa96fj'),
        }
        for isin,(when,time,path) in expected.items():
            with self.subTest(isin=isin),patch.object(p,'open_public_page') as network, \
                    patch.object(q,'get_issuer_quote') as issuer:
                result=q.get_quote(isin)
                network.assert_not_called()
                issuer.assert_not_called()
            self.assertTrue(result['productVerified'])
            self.assertEqual(result['metadata']['status'],2)
            self.assertFalse(result['eligible'])
            self.assertFalse(result['found'])
            self.assertEqual(result['terminalEvidence']['confirmedOn'],when)
            self.assertEqual(result['terminalEvidence']['eventTimeText'],time)
            self.assertTrue(result['sourceUrl'].endswith(path))
            self.assertFalse(result['terminalEvidence']['tradeApproved'])
            self.assertNotIn('leverage',result)
            self.assertNotIn('askAt',result)
        self.assertNotIn('DE000FE2JJ20',p.TERMINAL)

    def test_official_bnp_gold_knockouts_are_terminal_without_relooking_up_quotes(self):
        # BNP official product pages confirmed both exact ISINs as knocked out
        # on 19 Nov 2026. Visible DEGIRO 0,001 EUR last prices and unavailable
        # bid/ask are NOT part of this issuer lifecycle evidence.
        expected = {
            'DE000PJ74D83': (3692.9491, '/DE000PJ74D83/'),
            'DE000PJ77NE7': (3717.4396, '/DE000PJ77NE7/'),
        }
        for isin, (barrier, path) in expected.items():
            with self.subTest(isin=isin), patch.object(p,'open_public_page') as external, \
                    patch.object(q,'get_issuer_quote') as issuer:
                r=q.get_quote(isin)
                external.assert_not_called()
                issuer.assert_not_called()
            self.assertTrue(r['productVerified'])
            self.assertFalse(r['eligible'])
            self.assertFalse(r['found'])
            self.assertEqual(r['metadata']['status'],2)
            self.assertTrue(r['metadata']['tradingHalted'])
            self.assertEqual(r['metadata']['direction'],'LONG')
            self.assertEqual(r['metadata']['underlyingType'],'SPOT')
            self.assertEqual(r['metadata']['ko'],barrier)
            self.assertEqual(r['terminalEvidence']['confirmedOn'],'2026-11-19')
            self.assertEqual(r['terminalEvidence']['status'],'knocked_out')
            self.assertTrue(r['sourceUrl'].endswith(path))
            self.assertNotIn('bid',r)
            self.assertNotIn('ask',r)
            self.assertNotIn('leverage',r)
            self.assertNotIn('bidAt',r)
            self.assertFalse(r['terminalEvidence']['tradeApproved'])
        self.assertNotIn('DE000SX7PE74',p.TERMINAL)  # SG not issuer-confirmed

    def test_no_more_stuttgart_requests(self):
        terms=p.parse_page(PAGE,ISIN,NOW)
        with patch.object(p,'get_product',return_value=terms),patch.object(q,'get_issuer_quote',return_value={'found':False}),patch('stuttgart_products.urlopen') as old,patch('onvista_backup.fetch',return_value=None):
            r=q.get_quote(ISIN)
            self.assertEqual(r['source'],terms['source']);old.assert_not_called()
    def test_dated_issuer_does_not_wait_for_secondary_or_accept_older_terms(self):
        primary = dict(isin=ISIN, productVerified=True, found=False, eligible=False,
                       metadata=dict(status=1, termsDated=True),
                       conditions={'ko': {'value':4074.353817, 'dateText':'07.10.2026'}})
        with patch.object(q,'get_issuer_quote',return_value=primary), patch.object(p,'get_product') as secondary:
            result=q.get_quote(ISIN)
        secondary.assert_not_called()
        self.assertEqual(result['conditions'],primary['conditions'])
        self.assertFalse(result['eligible'])

    def test_secondary_remains_available_when_primary_unavailable(self):
        fallback=p.parse_page(PAGE,ISIN,NOW)
        calls=[]
        def primary(_):
            calls.append('issuer'); return dict(found=False, productVerified=False)
        def secondary(_):
            calls.append('secondary'); return fallback
        with patch.object(q,'get_issuer_quote',side_effect=primary), patch.object(p,'get_product',side_effect=secondary):
            result=q.get_quote(ISIN)
        self.assertEqual(calls,['issuer','secondary'])
        self.assertEqual(result['conditions'],fallback['conditions'])
        self.assertFalse(result['eligible'])

    def test_403_cached_as_failure_and_not_retried_in_a_loop(self):
        from urllib.error import HTTPError
        with patch.dict(p._CACHE,{},clear=True),patch.object(p,'open_public_page',side_effect=HTTPError('public',403,'Denied',{},None)) as net:
            a=p.get_product(ISIN);b=p.get_product(ISIN)
            self.assertEqual(a['sourceFailureCode'],'HTTP_403');self.assertEqual(net.call_count,1)


    def test_conflicting_identity_inside_terms_is_never_approved(self):
        # #726: Correct page heading, but a DIFFERENT ISIN in Stammdaten.
        # The original terms must not be associated with the requested product.
        mismatched = PAGE.replace(
            'Symbol -- ISIN ' + ISIN + ' WKN',
            'Symbol -- ISIN DE000FG5GUT1 WKN',
        )
        self.assertNotEqual(mismatched, PAGE)
        self.assertIn('WKN: FG5GUT ISIN: ' + ISIN, mismatched)
        with self.assertRaises(ValueError):
            p.parse_page(mismatched, ISIN, NOW)
        # Independent second mismatch: correct header and exact ISIN, wrong
        # internal WKN. Neither identifier may certify the other.
        wrong_wkn = PAGE.replace(
            'Symbol -- ISIN ' + ISIN + ' WKN FG5GUT',
            'Symbol -- ISIN ' + ISIN + ' WKN FG5GUA',
        )
        self.assertNotEqual(wrong_wkn, PAGE)
        with self.assertRaises(ValueError):
            p.parse_page(wrong_wkn, ISIN, NOW)

    def test_wrong_exact_isin_never_confirms_public_terms(self):
        # Regression guard for missing/incorrect public product identity evidence.
        wrong_page = PAGE.replace(ISIN, 'DE000FG5GUT1')
        with self.assertRaises(ValueError):
            p.parse_page(wrong_page, ISIN, NOW)

if __name__=='__main__':unittest.main()
