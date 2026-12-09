"""Actual original SQLite review versus bounded Cloudflare research plans."""
import copy
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import early_warning_external_review as original
import paper_classic_cloudflare as classic
import paper_classic_repeat_rehearsal as rehearsal
from paper_classic_warning_review import plan_review

T = int(datetime(2026, 12, 9, 9, tzinfo=timezone.utc).timestamp()*1000)


def inputs(offset=0, *, source_offset=None, price=4000., confirmation=False):
    now=T+offset
    source=now if source_offset is None else T+source_offset
    _,market,choice,quotes=rehearsal.observation('entry')
    plan=dict(kind='candidate',direction='LONG',entry=price,stop=price-20,target=price+40,unit='USD/oz')
    market.update(price=price,dataAt=source,direction='LONG' if confirmation else 'NEUTRAL',
        plan=plan,warningPaperPlan=plan,analysisBarAt=T if confirmation else T-300000,
        entryTiming='five-minute-confirmation',confirmationAt=None,atr=5,
        analysisSnapshot={'adx':25},dmi={'frames':{'15m':{'available':True,'direction':'LONG'}}},
        earlyWarning=dict(version='early-warning-v2',available=True,state='active',comparisonOnly=True,
            affectsApproval=False,extensionRisk=False,direction='LONG',signalBarAt=T,
            expiresAt=T+900000,invalidationPrice=3800))
    spot=dict(is_genuine_xauusd_spot=True,xaus_is_spot=True,estimated=False,xaus=price,
        spot_price_as_of=datetime.fromtimestamp(source/1000,timezone.utc).isoformat())
    bars=[dict(openTime=(now//300000-20+i)*300000,open=4000,close=4000,low=3998,high=4001,
        source='biquote · XAU/USD Broker/MT5',instrument='XAU/USD',isOpen=False,
        providerIsOpen=False,estimated=False) for i in range(20)]
    for quote in quotes.values():
        quote.update(bidAt=source,askAt=source,quoteAt=source)
        quote['metadata']['currency']='EUR'
        quote['conditions']['ko']['dateText']='09.12.2026'
    selections={p:copy.deepcopy(choice) for p in classic.original.ACTIVE_PROFILES}
    return dict(now=now,bundle={'spots':spot,'history':{'bars_by_tf':{'5m':bars}}},
                market=market,selections=selections,quotes=quotes)


def state(cases=(),previous=None,count=None,occupied=None):
    return dict(version=original.VERSION,previousSlot=previous,cases=list(cases),
                count=len(cases) if count is None else count,occupied=occupied)


def calculate(before,data):
    return plan_review(before,data['bundle'],data['market'],data['selections'],
                       data['quotes'],data['now'],classic.used_quote_expiry)


class ClassicWarningTests(unittest.TestCase):
    def test_full_original_reference_through_all_horizons(self):
        saved={};previous=None
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'original.sqlite3'
            for offset in range(0,3900001,30000):
                data=inputs(offset,price=4000+offset/600000,confirmation=offset>=300000)
                active=[v for _,v in sorted(saved.items()) if v['status']=='open']
                key=f'{original.VERSION}:{T}:LONG'
                before=state(active,previous,len(saved),key if key in saved and saved[key]['status']!='open' else None)
                after=calculate(before,data)
                for case in after['cases']:saved[case['id']]=case
                # Native legacy adapter derives the same normal close clock.
                market=copy.deepcopy(data['market'])
                market['confirmationAt']=market['analysisBarAt']+300000
                result=original.tick(path,data['bundle'],market,
                    {'warning':data['selections']['early1000dec'],'confirmed':data['selections']['normal1000dec']},
                    data['quotes'],data['now'])
                with sqlite3.connect(path) as db:
                    expected={k:json.loads(v) for k,v in db.execute('SELECT id,payload FROM review')}
                self.assertEqual(saved,expected)
                self.assertEqual((after['outcome'],after['active'],after['newCase']),
                                 (result['status'],result['active'],result['newCase']))
                previous=data['now']//30000
        case=next(iter(saved.values()))
        self.assertEqual(case['status'],'complete')
        for name in original.ARM_NAMES:
            self.assertEqual(set(case['arms'][name]['horizons']),set(map(str,original.HORIZONS)))
        self.assertEqual(case['arms']['early30']['decisionAt'],T+30000)
        self.assertEqual(case['arms']['confirmed']['confirmationAt'],T+300000)
        product=case['arms']['early0']['horizons']['1']['product']
        self.assertEqual(product['status'],'observed-issuer-model')
        self.assertFalse(product['actualNetVerified'])
        self.assertFalse(product['brokerExecutionVerified'])

    def test_old_spot_does_not_start_delay_clock_early(self):
        data=inputs(20000,source_offset=0)
        first=calculate(state(),data)['cases'][0]
        later=calculate(state([first]),inputs(30000))['cases'][0]
        self.assertEqual(later['arms']['early30']['status'],'waiting')
        later=calculate(state([later]),inputs(60000))['cases'][0]
        self.assertEqual(later['arms']['early30']['entryAt'],T+60000)

    def test_source_gap_and_missed_horizon_are_not_backfilled(self):
        first=calculate(state(),inputs())['cases'][0]
        gap=calculate(state([first]),inputs(120000))['cases'][0]
        self.assertEqual(gap['status'],'complete')
        self.assertEqual(gap['closeReason'],'original-gap')
        self.assertEqual(gap['arms']['early0']['horizons'],{})

    def test_missed_horizon_inside_allowed_gap_stays_inconclusive(self):
        case=calculate(state(),inputs())['cases'][0]
        for offset in range(30000,270001,30000):
            case=calculate(state([case]),inputs(offset))['cases'][0]
        case=calculate(state([case]),inputs(360000))['cases'][0]
        self.assertEqual(case['arms']['early0']['horizons']['5'],
                         {'status':'inconclusive','reason':'horizon-clock-missed'})

    def test_terminal_product_has_no_invented_settlement(self):
        case=calculate(state(),inputs())['cases'][0]
        data=inputs(60000)
        for quote in data['quotes'].values():quote['metadata']['status']=2
        result=calculate(state([case]),data)['cases'][0]
        product=result['arms']['early0']['horizons']['1']['product']
        self.assertEqual(product,{'status':'unpriced','reason':'product-terminal-settlement-unknown'})
        self.assertNotIn('netEur',product)

    def test_duplicate_source_cannot_enter_later_arms(self):
        first=calculate(state(),inputs())['cases'][0]
        repeated=calculate(state([first]),inputs(30000,source_offset=0))
        self.assertEqual(repeated['cases'],[])
        self.assertFalse(repeated['newCase'])

    def test_unverified_or_estimated_spot_never_seeds(self):
        for value in (True,None):
            data=inputs();data['bundle']['spots']['estimated']=value
            result=calculate(state(),data)
            self.assertFalse(result['newCase'])
            self.assertEqual(result['cases'],[])

    def test_missing_stale_and_chf_products_remain_unpriced(self):
        for kind in ('missing','stale','chf'):
            data=inputs()
            if kind=='missing':data['quotes']={}
            else:
                for quote in data['quotes'].values():
                    if kind=='stale':quote.update(bidAt=T-90001,askAt=T-90001,quoteAt=T-90001)
                    else:quote['metadata']['currency']='CHF'
            result=calculate(state(),data)
            self.assertIsNone(result['quoteExpiresAt'])
            self.assertEqual(result['cases'][0]['arms']['early0']['product']['status'],'unpriced')

    def test_accepted_old_bid_limits_research_commit(self):
        data=inputs()
        for quote in data['quotes'].values():quote['bidAt']=T-89000
        result=calculate(state(),data)
        self.assertEqual(result['cases'][0]['arms']['early0']['product']['status'],'observing')
        self.assertEqual(result['quoteExpiresAt'],T+1001)

    def test_wrong_episode_never_confirms(self):
        case=calculate(state(),inputs())['cases'][0]
        data=inputs(60000,confirmation=True)
        data['market']['earlyWarning']['signalBarAt']=T+300000
        result=calculate(state([case]),data)['cases'][0]
        self.assertEqual(result['arms']['confirmed']['status'],'waiting')
        self.assertEqual(result['arms']['confirmed']['lastUnpairedReason'],'different-warning-episode')

    def test_archive_presence_and_capacity_do_not_export_history(self):
        key=f'{original.VERSION}:{T}:LONG'
        result=calculate(state(count=1,occupied=key),inputs())
        self.assertEqual(result['outcome'],'duplicate-warning')
        self.assertEqual(result['cases'],[])
        result=calculate(state(count=4096),inputs())
        self.assertEqual(result['outcome'],'capacity-deferred')
        self.assertEqual(result['cases'],[])

    def test_external_guard_includes_empty_render_markers(self):
        for key in ('RENDER','RENDER_SERVICE_ID','RENDER_EXTERNAL_URL'):
            with patch.dict('os.environ',{key:''}),self.assertRaisesRegex(ValueError,'external'):
                calculate(state(),inputs())


if __name__=='__main__':
    unittest.main()
