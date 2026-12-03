import copy
import unittest
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

import product_estimate as e
import product_quotes as q
import sg_quotes as sg
from test_sg_quotes import fixture, NOW, AT, ISIN
from test_sg_futures import future_fixture


class ProductEstimateTests(unittest.TestCase):
    def setUp(self):
        self.patches=[patch.object(e,'_anchors',{}),patch.object(e,'_history',{}),patch.object(sg,'_INPUT_CACHE',{})]
        for p in self.patches:p.start()
        self.addCleanup(lambda:[p.stop() for p in reversed(self.patches)])

    def anchor(self):
        data=fixture()
        result=sg.parse_snapshot(*data,ISIN,NOW)
        self.assertTrue(result['eligible'])
        return result,data

    def inputs(self,data,now,gold=4201.4,fxrate=.884):
        spot,fx=copy.deepcopy(data[3]),copy.deepcopy(data[4])
        spot.update(spot_usd_oz=gold,price_as_of=now.isoformat())
        fx.update(data_updated_at=now.isoformat(),effective_at={'EUR':now.isoformat()},rates={'EUR':fxrate})
        # Publish after any in-flight refresh. Cache lifetime uses the adapter's
        # monotonic clock; the historical source timestamps remain in the data.
        for kind, value in (('spot', spot), ('fx', fx)):
            with sg._INPUT_LOCKS[kind]:
                sg._INPUT_CACHE[kind] = (time.monotonic(), value)
        return spot,fx

    def test_validation_uses_old_anchor_before_reanchoring(self):
        import estimate_quality as quality
        with patch.object(quality,'_pending',{}), patch.object(quality,'_errors',{}), patch.object(quality,'_seen',{}):
            first,data=self.anchor()
            later=NOW+timedelta(seconds=40)
            observed=copy.deepcopy(first)
            for k in ('bidAt','askAt','spotAt','fxAt','fxDataAt','fxEffectiveAt'):
                observed[k]=later.isoformat()
            observed['bid']+=.5;observed['ask']+=.5
            # Independent gold/FX stayed constant: expected forecast is the
            # old product price, so the measured difference must be EUR .50.
            e.remember(observed,observed['productModel'],later)
            measured=quality.quality(e.quality_key(observed['productModel'],'ask'),50,later)
            self.assertEqual(measured['sampleCount'],1)
            self.assertAlmostEqual(measured['maxAbsoluteError'],.5)
            self.assertFalse(measured['ready'])
            forward=quality.quality(e.forward_key(observed['productModel'],'ask'),50,later)
            self.assertEqual(forward['sampleCount'],0)

    def test_frozen_forecast_is_compared_when_original_returns(self):
        import estimate_quality as quality
        with patch.object(quality,'_pending',{}),patch.object(quality,'_errors',{}),patch.object(quality,'_seen',{}),patch.object(quality,'_truth_receipts',{}):
            first,data=self.anchor();later=NOW+timedelta(seconds=40)
            spot,fx=self.inputs(data,later,first['leverageInputs']['spotUsd'],first['leverageInputs']['usdEur'])
            predicted=e.current(first['productModel'],spot,fx,later)
            self.assertTrue(predicted['available'])
            self.assertEqual(predicted['forwardValidation']['sampleCount'],0)
            observed=copy.deepcopy(first)
            for k in ('bidAt','askAt','spotAt','fxAt','fxDataAt','fxEffectiveAt'):observed[k]=later.isoformat()
            observed['bid']+=.5;observed['ask']+=.5
            e.remember(observed,observed['productModel'],later+timedelta(seconds=1))
            measured=quality.quality(e.forward_key(observed['productModel'],'ask'),40,later+timedelta(seconds=2))
            self.assertEqual(measured['sampleCount'],1)
            self.assertAlmostEqual(measured['maxAbsoluteError'],.5,places=3)
            self.assertFalse(measured['ready'])

    def test_short_product_formula_and_current_fx(self):
        result,data=self.anchor();now=NOW+timedelta(seconds=110)
        spot,fx=self.inputs(data,now,4201.4,.885)
        # A background spot reader must keep the supplied snapshot. An expired
        # cache entry would fetch the older provider fixture and erase it here.
        with patch.object(q, 'issuer_json', return_value=data[3]) as provider:
            with ThreadPoolExecutor(max_workers=1) as reader:
                self.assertEqual(reader.submit(sg.market_input, 'spot').result(timeout=2), spot)
            provider.assert_not_called()
        stale=q.freshness(result,now);c=stale['calculatedProduct']
        self.assertTrue(c['available'], c.get('reason'));self.assertFalse(stale['eligible'])
        gold0=result['leverageInputs']['spotUsd'];fx0=result['leverageInputs']['usdEur']
        strike=result['productModel']['strike']
        expected=result['ask']-.1*((4201.4-strike)*.885-(gold0-strike)*fx0)
        self.assertAlmostEqual(c['askEur'],expected,places=4)
        self.assertEqual(c['priceAt'],now.isoformat())
        self.assertFalse(c['eligible']);self.assertEqual(stale['price'],result['price'])
        self.assertEqual(stale['priceKind'],'calculated')
        self.assertAlmostEqual(c['askEur']-c['bidEur'],result['ask']-result['bid'])

    def test_long_model_moves_with_gold_and_observed_quote_has_precedence(self):
        result,data=self.anchor();now=NOW+timedelta(seconds=110)
        model=dict(result['productModel'],direction='LONG',ko=3900,strike=3900)
        anchor=next(iter(e._anchors.values()));anchor=dict(anchor,**model)
        spot,fx=self.inputs(data,now,anchor['underlyingPriceUsd']+10)
        c=e.calculate(model,anchor,spot,fx,now)
        self.assertTrue(c['available']);self.assertAlmostEqual(c['askEur'],anchor['ask']+.884)
        current=q.freshness(result,NOW)
        self.assertEqual(current['priceKind'],'observed-issuer')
        self.assertNotIn('calculatedProduct',current)

    def test_failure_without_anchor_or_with_changed_terms(self):
        result,data=self.anchor();now=NOW+timedelta(seconds=110)
        spot,fx=self.inputs(data,now)
        self.assertFalse(e.calculate(result['productModel'],None,spot,fx,now)['available'])
        anchor=next(iter(e._anchors.values()))
        for k,v in [('underlying','SILVER'),('ratio',.01),('strike',4461),('ko',4461),('direction','LONG'),('classification',1)]:
            out=e.calculate(dict(result['productModel'],**{k:v}),anchor,spot,fx,now)
            self.assertFalse(out['available']);self.assertNotIn('priceEur',out)

    def test_stale_future_inputs_closed_session_ko_and_old_reference_block(self):
        result,data=self.anchor();now=NOW+timedelta(seconds=110)
        spot,fx=self.inputs(data,now)
        anchor=next(iter(e._anchors.values()));model=result['productModel']
        bad=[]
        for at in [(now-timedelta(seconds=61)).isoformat(),(now+timedelta(seconds=1)).isoformat()]:
            bad.append((dict(spot,price_as_of=at),fx))
            bad.append((spot,dict(fx,data_updated_at=at)))
            bad.append((spot,dict(fx,effective_at={'EUR':at})))
        bad.extend([(dict(spot,spot_usd_oz=model['ko']),fx),(spot,dict(fx,market_session='closed'))])
        for s,x in bad:self.assertFalse(e.calculate(model,anchor,s,x,now)['available'])
        old=dict(anchor,referenceAt=(now-timedelta(seconds=1801)).isoformat())
        self.assertFalse(e.calculate(model,old,spot,fx,now)['available'])
        expired=dict(model,tradingEndAt=(now-timedelta(seconds=1)).isoformat())
        self.assertFalse(e.calculate(expired,anchor,spot,fx,now)['available'])

    def test_anchor_requires_tightly_aligned_observations(self):
        data=fixture();data[2]['quote']['datetimeBid']=(NOW-timedelta(seconds=20)).isoformat()
        result=sg.parse_snapshot(*data,ISIN,NOW)
        self.assertTrue(result['eligible']);self.assertFalse(e._anchors)

    def test_source_outage_falls_back_but_identity_error_does_not(self):
        result,data=self.anchor();now=NOW+timedelta(seconds=110)
        self.inputs(data,now)
        # Local, previously supplied model evidence can still be calculated.
        fallback=sg.restore_product_model(q.parse_sg(data[0],data[1],ISIN,now),data[0],data[1])
        fallback=q.freshness(fallback,now)
        self.assertTrue(fallback['calculatedProduct']['available'])
        self.assertFalse(fallback['found'])
        with patch.object(sg,'fetch_snapshot') as fetch, patch.object(sg,'market_input') as market:
            blocked=sg.get_quote(data[0],data[1],ISIN)
        fetch.assert_not_called();market.assert_not_called()
        self.assertTrue(blocked['sourceDisabled'])

    def test_other_verified_sg_products_share_only_the_exact_future_basis(self):
        product,props,*_=future_fixture()
        with patch.dict(sg.PRODUCT_IDS,{},clear=True),patch.object(q,'get_quote') as shared:
            out=sg.get_quote(product,props,ISIN)
        shared.assert_not_called();self.assertTrue(out['sourceDisabled'])
        self.assertNotIn('futureResearch',out)


if __name__ == '__main__':unittest.main()

