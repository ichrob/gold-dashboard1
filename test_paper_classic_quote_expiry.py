"""Offline source-clock regressions for the private Cloudflare commit gate."""
import copy
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import paper_classic_cloudflare as model
import swissquote_quotes


NOW = int(datetime(2026, 12, 9, 10, tzinfo=timezone.utc).timestamp() * 1000)
ISIN = 'DE000FG14AV8'  # Existing public parser fixture; all values below are synthetic.


def at(age):
    return datetime.fromtimestamp((NOW-age)/1000, timezone.utc).isoformat()


def quote(**changes):
    return dict(isin=ISIN, found=True, marketOpen=True, currency='EUR',
                source='synthetic issuer', bid=1, ask=2,
                bidAt=NOW-89000, askAt=NOW-1000, **changes)


class ClassicQuoteExpiryTests(unittest.TestCase):
    def test_oldest_original_side_controls_deadline_without_mutation(self):
        raw = quote(checkedAt=NOW, quoteAt=NOW)
        saved = copy.deepcopy(raw)
        self.assertEqual(model.used_quote_expiry({ISIN: raw}, ISIN, NOW), NOW+1001)
        self.assertEqual(raw, saved)

    def test_inclusive_original_age_and_submillisecond_clock(self):
        raw = quote()
        raw['bidAt'] = NOW-90000
        self.assertEqual(model.used_quote_expiry({ISIN: raw}, ISIN, NOW), NOW+1)
        raw['bidAt'] += 0.25
        self.assertEqual(model.used_quote_expiry({ISIN: raw}, ISIN, NOW), NOW+1)

    def test_missing_stale_future_or_research_pair_supplies_no_deadline(self):
        for change in ({'bidAt': NOW-90001}, {'askAt': NOW+1}, {'ask': None},
                       {'isExecutableQuote': False}, {'priceKind': 'issuer-chart'}):
            with self.subTest(change=change):
                raw = dict(quote(), **change)
                self.assertIsNone(model.used_quote_expiry({ISIN: raw}, ISIN, NOW))
        self.assertIsNone(model.used_quote_expiry({}, ISIN, NOW))

    def test_paper_backup_keeps_its_original_clock(self):
        raw = dict(isin=ISIN, found=False, productVerified=True, currency='EUR',
                   metadata={'status': 1, 'issuerExchangeCode': 'CBDE'}, checkedAt=NOW,
                   secondaryQuote=dict(isin=ISIN, currency='EUR', bid=1, ask=2,
                       bidAt=at(89000), askAt=at(89000), quoteAt=at(89000),
                       source='comdirect · SG LiveTrading', venue='LT Societe Generale',
                       priceKind='market-observation', delayed=False,
                       isExecutableQuote=False, degiroExecutable=False))
        saved = copy.deepcopy(raw)
        self.assertEqual(model.used_quote_expiry({ISIN: raw}, ISIN, NOW), NOW+1001)
        self.assertEqual(raw, saved)

    def test_chf_conversion_expires_at_oldest_original_fx_clock(self):
        raw = dict(isin=ISIN, found=False, productVerified=True, currency='CHF',
                   metadata=dict(status=1, issuerExchangeCode='CBSW', currency='CHF', direction='LONG'),
                   thirdQuote=dict(isin=ISIN, currency='CHF', direction='LONG', bid=1, ask=2,
                       source=swissquote_quotes.SOURCE, sourceUrl=swissquote_quotes.source_url(ISIN),
                       venue='Swiss DOTS', bidAt=at(1000), askAt=at(1000), quoteAt=at(1000),
                       marketOpen=True, priceKind='market-observation', delayed=False,
                       isExecutableQuote=False, degiroExecutable=False))
        fx = dict(result='success', base='USD', market_session='open',
                  sources={'EUR': 'live', 'CHF': 'live'}, rates={'EUR': .9, 'CHF': .8},
                  data_updated_at=at(1000), effective_at={'EUR': at(1000), 'CHF': at(89000)})
        saved = copy.deepcopy(raw)
        with patch('sg_quotes.market_input', return_value=fx):
            self.assertEqual(model.used_quote_expiry({ISIN: raw}, ISIN, NOW), NOW+1001)
            fx['effective_at']['CHF'] = at(90001)
            self.assertIsNone(model.used_quote_expiry({ISIN: raw}, ISIN, NOW))
        self.assertEqual(raw, saved)


if __name__ == '__main__':
    unittest.main()
