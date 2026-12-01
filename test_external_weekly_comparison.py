from datetime import datetime, timezone
import json
import os
import subprocess
import unittest
from unittest.mock import Mock, patch
import storage_decision_weekly as weekly
import storage_decision_learning as daily


class ExternalWeeklyTests(unittest.TestCase):
    def test_all_horizons_match_python_across_dst_and_half_cent(self):
        end=int(datetime(2026,10,30,tzinfo=timezone.utc).timestamp())
        rows=[]
        for slot in range(end-14*weekly.DAY,end,weekly.DAY):
            day,start,_=daily._window(slot)
            observed=8 if day.weekday()<4 else 0
            if not observed:
                continue
            import datetime as dt
            bars=[]
            for i in range(observed):
                hour=start+dt.timedelta(hours=i)
                at=int(hour.timestamp()*1000)+1000
                price=101 if i==0 and day.weekday()==0 else 99
                bars.append((hour,at,100,True,daily.RULE,"LONG","SHORT",
                    *[{"price":price,"at":at+60000*h} for h in daily.HORIZONS]))
            rows.append((slot,daily.project(daily.summarize(bars,slot))))
        script="""import {weeklyDecisionSummary} from './ops/source-state/worker.mjs';
import {readFileSync} from 'node:fs';
console.log(JSON.stringify(weeklyDecisionSummary(...JSON.parse(readFileSync(0,'utf8')))));"""
        run=subprocess.run(['node','--input-type=module','-e',script],check=True,text=True,
                           input=json.dumps([rows,end]),capture_output=True)
        result=json.loads(run.stdout)
        self.assertEqual(result,weekly.summarize(rows,end))
        self.assertEqual(result['recent']['horizons']['60']['activeHitRatePct'],3.12)
        result['calculationProvider']='cloudflare'
        conn=Mock()
        with patch.dict(os.environ,{'BOB_SOURCE_D1_TOKEN':'fixture','BOB_EXTERNAL_HISTORY_REPORTS':'0'}),patch(
                'status_views.rpc',return_value={'storage-health':{'report':result}}):
            cached=weekly.report(conn,datetime.fromtimestamp(end,timezone.utc))
        self.assertEqual(weekly.project(cached)['resultReadFrom'],'turso')
        conn.transaction.assert_not_called()
