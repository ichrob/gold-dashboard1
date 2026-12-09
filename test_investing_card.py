import json
import unittest
import investing_card as c


class InvestingCardTests(unittest.TestCase):
    def fixture(self):
        return dict(instrumentId='8830', instrument=dict(
            base=dict(id='8830', path='/commodities/gold', isCfd=True, isActive=True, isOpen=True),
            commodityData=dict(unit='_instr_unit_troy_ounce'),
            price=dict(currency='USD', last=4170.45, change=-1.65, changePcr=-.04,
                       isDelayed=False, lastUpdateTime='1791153271000')))

    def parse(self, state, age=10):
        body='<script id="__NEXT_DATA__">'+json.dumps(dict(props=dict(pageProps=dict(state=dict(commodityStore=state)))))+'</script>'
        return c.parse(body, 1791153271 + age)

    def test_friday_close_cfd_stays_visible_without_false_stale_label(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from unittest.mock import patch
        tz = ZoneInfo('Europe/Zurich')
        stamp = lambda day, hour, minute: datetime(2026, 10, day, hour, minute, tzinfo=tz).timestamp()
        friday = stamp(9, 23, 1)
        saturday = stamp(10, 6, 0)
        q = {'at': datetime.fromtimestamp(friday, ZoneInfo('UTC')).isoformat(),
             'price': 4200., 'realtimeCfd': False, 'note': 'CFD-Kurs nicht aktuell'}
        closed = c.aged(q, now=saturday)
        self.assertEqual(closed['note'], 'Markt geschlossen · letzter CFD-Kurs')
        self.assertFalse(closed['realtimeCfd'])
        self.assertEqual(c.aged(q, now=stamp(12, 0, 0))['note'], 'CFD-Kurs nicht aktuell')
        with patch.object(c, '_health', {'state': 'stale', 'sourceAt': q['at'], 'lastCheckedAt': friday}), patch.object(c.time, 'time', return_value=saturday):
            self.assertEqual(c.health()['state'], 'closed')
        # A source outage is still a genuine service error during the weekend.
        with patch.object(c, '_health', {'state': 'unavailable', 'sourceAt': q['at'], 'lastCheckedAt': friday}), patch.object(c.time, 'time', return_value=saturday):
            self.assertEqual(c.health()['state'], 'unavailable')

    def test_weekend_collector_sleeps_without_network(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from unittest.mock import patch
        import threading
        friday = datetime(2026, 10, 9, 23, 0, tzinfo=ZoneInfo('Europe/Zurich')).timestamp()
        saturday = datetime(2026, 10, 10, 6, 0, tzinfo=ZoneInfo('Europe/Zurich')).timestamp()
        stop = threading.Event()
        def wait(seconds):
            self.assertGreater(seconds, 60 * 60)
            stop.set()
            return True
        with patch.object(c.time, 'time', return_value=saturday), patch.object(c, '_health', {'state': 'current', 'sourceAt': datetime.fromtimestamp(friday, ZoneInfo('UTC')).isoformat(), 'lastCheckedAt': friday}), patch.object(c, 'collect_once') as poll, patch.object(stop, 'wait', side_effect=wait):
            c._collect(stop)
            poll.assert_not_called()
            self.assertEqual(c._health['state'], 'closed')

    def test_provider_declared_closed_is_not_reported_as_fresh_on_holiday(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from unittest.mock import patch
        state=self.fixture()
        state['instrument']['base']['isOpen']=False
        q=self.parse(state)
        self.assertIs(q['providerMarketOpen'], False)
        self.assertFalse(q['realtimeCfd'])
        self.assertIn('geschlossen',q['note'])
        with patch.object(c, 'fetch', return_value=q),patch.object(c.time,'time',return_value=datetime.fromisoformat(q['at']).timestamp()+15),patch.object(c,'_health', {'state':'starting', 'sourceAt':None,'lastCheckedAt':None}):
            c.collect_once()
            self.assertEqual(c._health['state'],'closed')

    def test_original_time_and_provider_change(self):
        q=self.parse(self.fixture())
        self.assertEqual(q['at'], '2026-10-04T22:34:31+00:00')
        self.assertEqual(q['changePct'], -.04)
        self.assertTrue(q['realtimeCfd'])
        self.assertFalse(q['isExchangeRealtime'])

    def test_stale_closed_and_delayed_never_realtime(self):
        self.assertFalse(self.parse(self.fixture(), 121)['realtimeCfd'])
        for section, key, value in [('base', 'isOpen', False), ('price', 'isDelayed', True), ('price', 'isDelayed', None)]:
            state=self.fixture(); state['instrument'][section][key]=value
            self.assertFalse(self.parse(state)['realtimeCfd'])

    def test_bad_identity_time_and_price_rejected(self):
        for section, key, value in [('base','id','1'), ('base','isCfd',False),
                                   ('price','currency','EUR'), ('price','last',True),
                                   ('price','last',float('nan')), ('price','lastUpdateTime','00:34:31')]:
            state=self.fixture();state['instrument'][section][key]=value
            with self.assertRaises(ValueError):self.parse(state)
        with self.assertRaises(ValueError):self.parse(self.fixture(), -10)


    def test_missing_json_unit_requires_explicit_visible_one_troy_ounce(self):
        state=self.fixture()
        del state['instrument']['commodityData']['unit']
        nextdata='<script id="__NEXT_DATA__">'+json.dumps(
            dict(props=dict(pageProps=dict(state=dict(commodityStore=state)))))+'</script>'
        from unittest.mock import patch
        import html
        with self.assertRaises(ValueError):
            c.parse(nextdata, 1791153281)
        # This is the public unit displayed on the same German gold page;
        # the strict CFD ID, USD currency and timestamp requirements still run.
        visible='<div>Einheit</div><div>1 Feinunze</div>'
        parsed=c.parse(nextdata+visible,1791153281)
        self.assertEqual(parsed['unitEvidence'],'provider-visible-1-feinunze')
        self.assertTrue(parsed['realtimeCfd'])
        for invalid_visible in ('<div>Einheit</div><div>1 Kilogramm</div>',
                                '<script>Einheit: 1 Feinunze</script>',
                                '<div>Einheit</div><div>100 Feinunzen</div>',
                                '<div>Unrelated</div><div>1 Feinunze</div>'):
            with self.subTest(visible=invalid_visible):
                with self.assertRaises(ValueError):
                    c.parse(nextdata+invalid_visible,1791153281)
        state['instrument']['commodityData']['unit']='_instr_unit_kg'
        conflicting='<script id="__NEXT_DATA__">'+json.dumps(
            dict(props=dict(pageProps=dict(state=dict(commodityStore=state)))))+'</script>'
        with self.assertRaises(ValueError):
            c.parse(conflicting+visible,1791153281)
        state['instrument']['commodityData']['unit']=None
        state['instrument']['base']['id']='wrong'
        mismatched='<script id="__NEXT_DATA__">'+json.dumps(
            dict(props=dict(pageProps=dict(state=dict(commodityStore=state)))))+'</script>'
        with self.assertRaises(ValueError):
            c.parse(mismatched+visible,1791153281)

    def test_absent_percentage_not_invented(self):
        state=self.fixture();del state['instrument']['price']['changePcr']
        self.assertIsNone(self.parse(state)['changePct'])

    def test_hidden_or_unterminated_html_cannot_supply_unit_evidence(self):
        state = self.fixture()
        del state['instrument']['commodityData']['unit']
        nextdata = '<script id="__NEXT_DATA__">' + json.dumps(
            dict(props=dict(pageProps=dict(state=dict(commodityStore=state))))) + '</script>'
        for hidden in (
            '<!-- hidden > Einheit: 1 Feinunze -->',
            '<script>const unit = "Einheit: 1 Feinunze";',
            '<style>/* Einheit: 1 Feinunze',
            '<script/>Einheit: 1 Feinunze',
            '<style/>Einheit: 1 Feinunze',
            '<script/><style></style>Einheit: 1 Feinunze',
            '<script data-note=">">Einheit: 1 Feinunze</script>',
            '<style data-note=">">/* Einheit: 1 Feinunze */</style>',
            '<div data-unit="Einheit: 1 Feinunze">No unit here</div>',
        ):
            with self.subTest(hidden=hidden), self.assertRaisesRegex(
                    ValueError, 'Feinunzen-Einheit nicht bestätigt'):
                c.parse(nextdata + hidden, 1791153281)

    def test_page_unit_text_preserves_entities_and_tag_boundaries(self):
        state = self.fixture()
        del state['instrument']['commodityData']['unit']
        nextdata = '<script id="__NEXT_DATA__">' + json.dumps(
            dict(props=dict(pageProps=dict(state=dict(commodityStore=state))))) + '</script>'
        visible = '<DIV data-label=">">Einheit:</DIV><span>1&nbsp;Feinunze</span>'
        parsed = c.parse(nextdata + visible, 1791153281)
        self.assertEqual(parsed['unitEvidence'], 'provider-visible-1-feinunze')
        self.assertEqual(parsed['at'], '2026-10-04T22:34:31+00:00')
        self.assertTrue(parsed['realtimeCfd'])
        self.assertFalse(parsed['isExchangeRealtime'])

    def test_display_cfd_requires_explicit_december_identity_for_study(self):
        state=self.fixture()
        self.assertIsNone(self.parse(state)['declaredContract'])
        state['keyMetrics']=dict(month='Dez. 2026', settlement_day='2026-12-29T00:00:00Z', last_rollover_day='2026-08-27T00:00:00Z')
        self.assertEqual(self.parse(state)['declaredContract'], 'GCZ26')
        state['keyMetrics']['month']='Feb. 2027'
        self.assertIsNone(self.parse(state)['declaredContract'])


if __name__ == '__main__':unittest.main()
