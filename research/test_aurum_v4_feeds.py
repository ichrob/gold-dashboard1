import unittest
from aurum_v4_feeds import parse, ECB, FED, TREASURY


class Feeds(unittest.TestCase):
    def test_original_columns(self):
        fx = parse(ECB, b'<root><day time="2026-12-11"><v currency="CHF" rate=".98"/><v currency="USD" rate="1.1"/></day></root>', 1)
        self.assertEqual(fx['usd']['value'], 1.1)
        self.assertEqual(fx['chf']['unit'], 'EURCHF')
        self.assertEqual(fx['usd']['digest'], fx['chf']['digest'])
        rates = parse(TREASURY + '?data=x', b'<feed><entry><NEW_DATE>2026-12-10</NEW_DATE><BC_10YEAR>4.2</BC_10YEAR></entry></feed>', 1)
        self.assertEqual(rates['yield10']['value'], 4.2)
    def test_future_news_and_entities(self):
        rss = b'<rss><channel><item><link>https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm</link><pubDate>Wed, 09 Dec 2026 19:00:00 GMT</pubDate></item></channel></rss>'
        with self.assertRaises(ValueError):
            parse(FED, rss, 1)
        self.assertEqual(parse(FED, rss, 1797000000000)['fed']['date'], '2026-12-09')
        with self.assertRaises(ValueError):
            parse(ECB, b'<!DOCTYPE doc><doc/>', 1)
