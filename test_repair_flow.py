import base64
import copy
import json
import subprocess
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import bob_problems
import bob_problem_mirror
import repair_flow as flow

NOW = datetime(2026, 11, 11, 16, tzinfo=timezone.utc)
VALUE = dict(owner='chatgpt', acceptedAt='2026-11-11T14:00:00Z',
             progressAt='2026-11-11T14:30:00Z', nextCheckAt='2026-11-11T15:00:00Z', phase='awaiting-live')


class RepairFlowTests(unittest.TestCase):
    def issue(self):
        return dict(number=1572, title='[Bob KI-Hilfe] Wächter prüfen', user={'login':'ichrob'},
                    created_at='2026-11-11T13:00:00Z', updated_at='2026-11-11T14:30:00Z',
                    body='PRIVATE DETAILS\n' + flow.marker(VALUE, now=NOW.timestamp()).strip())

    def test_acknowledgement_survives_private_index_and_mirror_without_prose(self):
        report = bob_problems.from_issues([self.issue()], now=NOW)
        self.assertEqual(report['problems'][0]['repairFlow'], VALUE)
        self.assertNotIn('PRIVATE', str(report))
        payload = dict(version=1, checkedAt=report['checkedAt'], problems=report['problems'])
        response=Mock(); response.read.return_value=json.dumps(payload).encode()
        response.__enter__=Mock(return_value=response); response.__exit__=Mock(return_value=False)
        restored=bob_problem_mirror.read(opener=Mock(return_value=response),now=NOW)
        self.assertEqual(restored['problems'][0]['repairFlow'],VALUE)

    def test_untrusted_ambiguous_malformed_future_or_backdated_claim_not_accepted(self):
        source=self.issue()
        variants=[dict(source,user={'login':'outsider'}),dict(source,body=source['body']*2),
                  dict(source,body=source['body'].replace('phase=awaiting-live','phase=verified')),
                  dict(source,body=source['body'].replace('14:30:00','17:00:00')),
                  dict(source,body=source['body'].replace('14:00:00','12:00:00')),
                  dict(source,body=source['body'].replace('15:00:00','13:00:00')),
                  dict(source,body=source['body'].replace('2026-11-11','2026-99-11'))]
        for row in variants:
            with self.subTest(row=row):
                self.assertTrue(all('repairFlow' not in p for p in
                    bob_problems.from_issues([row],now=NOW)['problems']))

    def test_browser_fallback_projects_same_owner_evidence_as_server(self):
        source = self.issue()
        rows = [source]
        # All variants must pass the same trusted-source and timestamp checks.
        for n, (old, new) in enumerate([
            ('phase=awaiting-live', 'phase=verified'),
            ('2026-11-11T14:00', '2026-11-11T12:00'),
            ('2026-11-11T14:30', '2026-11-12T14:30'),
            ('2026-11-11T15:00', '2026-11-11T14:00'),
            ('2026-11-11T14:00', '2026-02-30T14:00'),
            ('PRIVATE DETAILS', flow.PREFIX),
        ], 1):
            rows.append(dict(source, number=n, body=source['body'].replace(old, new)))
        rows.append(dict(source, number=9, user={'login':'untrusted'},
                         title=bob_problems.issue_title(next(iter(bob_problems.CODES)))))
        at = int(NOW.timestamp() * 1000)
        script = bob_problems.PANEL.split(' const publicCodes=', 1)[1].split(' async function refresh()', 1)[0]
        harness = (f'const now={at}; Date.now=()=>now; let browserSnapshot,browserSnapshotAt;'
                   'const fetch=async()=>({ok:true,json:async()=>rows});'
                   'const rows=' + json.dumps(rows) + '; const publicCodes=' + script
                   + ' publicIndex().then(result=>console.log(JSON.stringify(result.problems)));')
        run = subprocess.run(['node', '-'], input=harness, text=True, capture_output=True, check=True)
        actual = {r['number']:r.get('repairFlow') for r in json.loads(run.stdout)}
        expected = {r['number']:r.get('repairFlow') for r in bob_problems.from_issues(rows, now=NOW)['problems']}
        self.assertEqual(actual, expected)
        self.assertEqual(actual[source['number']], VALUE)
        self.assertNotIn('PRIVATE', run.stdout)

    def test_missing_claim_not_inferred_from_testing_or_recent_issue_edit(self):
        row=self.issue(); row['body']='<!-- BOB_KI_STATUS:testing -->'
        index=bob_problems.from_issues([row],now=NOW)
        result=flow.summary(index,now=NOW.timestamp())
        self.assertEqual(result['declaredAccepted'],0)
        self.assertEqual(result['missingAcknowledgement'],1)
        self.assertIsNone(result['verifiedRepairRatePct'])

    def test_overdue_requires_fresh_index_and_does_not_claim_success(self):
        index=bob_problems.from_issues([self.issue()],now=NOW)
        before=copy.deepcopy(index)
        result=flow.summary(index,now=NOW.timestamp())
        self.assertEqual(result['overdueIssueNumbers'],[1572])
        self.assertEqual(result['oldestAcceptedAgeSeconds'],7200)
        self.assertIsNone(result['verifiedRepairDurationSeconds'])
        self.assertEqual(index,before)
        result=flow.summary(index,now=NOW.timestamp()+1201)
        self.assertEqual(result['status'],'stale')
        self.assertIsNone(result['overdueCount'])
        self.assertEqual(result['overdueIssueNumbers'],[])

    def test_actionable_summary_distinguishes_missing_claims_and_phases(self):
        row=self.issue()
        missing=dict(row, number=1573, body='<!-- BOB_KI_STATUS:testing -->')
        index=bob_problems.from_issues([row,missing],now=NOW)
        result=flow.summary(index,now=NOW.timestamp())
        self.assertEqual(result['missingAcknowledgementIssueNumbers'],[1573])
        self.assertEqual(result['phaseCounts']['awaiting-live'],1)
        self.assertEqual(sum(result['phaseCounts'].values()),1)
        stale=flow.summary(index,now=NOW.timestamp()+1201)
        self.assertEqual(stale['missingAcknowledgementIssueNumbers'],[])
        self.assertIsNone(stale['phaseCounts'])

    def test_browser_queue_prioritizes_due_then_undocumented_only_when_fresh(self):
        script=bob_problems.PANEL.split(' function repairQueue(',1)[1].split(' function report(item)',1)[0]
        rows=[dict(number=3,repairFlow=dict(VALUE,nextCheckAt='2026-11-11T17:00:00Z')),dict(number=2),dict(number=1,repairFlow=VALUE)]
        snapshot=dict(status='ok',checkedAt=NOW.isoformat(),problems=rows)
        harness=('function repairQueue('+script+'\nconst snapshot='+json.dumps(snapshot)+';'
                 +f'const now={int(NOW.timestamp()*1000)};'
                 +'const fresh=repairQueue(snapshot,now);const stale=repairQueue(snapshot,now+1200001);'
                 +'console.log(JSON.stringify([fresh.rows.map(r=>r.number),fresh.rows.filter(fresh.overdue).map(r=>r.number),stale.rows.map(r=>r.number),stale.rows.filter(stale.overdue)]));')
        run=subprocess.run(['node','-'],input=harness,text=True,capture_output=True,check=True)
        self.assertEqual(json.loads(run.stdout),[[1,2,3],[1],[3,2,1],[]])

    def test_unavailable_and_truncated_not_complete_or_zero_success(self):
        self.assertIsNone(flow.summary({},now=NOW.timestamp())['sampledCases'])
        index=bob_problems.from_issues([self.issue()],now=NOW); index['count']=1000
        self.assertTrue(flow.summary(index,now=NOW.timestamp())['truncated'])
        value=dict(VALUE,token='PRIVATE')
        self.assertEqual(flow.sanitize(value,now=NOW.timestamp()),VALUE)

    def test_actual_server_diagnostics_preserve_nested_flow_and_strip_extra_data(self):
        import server
        # This exercises the actual nested problems reader, not a synthetic
        # copy: the scalar fields() helper previously silently removed the dict.
        index=bob_problems.from_issues([self.issue()],now=NOW)
        index['problems'][0]['repairFlow']['secret']='PRIVATE'
        index['problems'][0]['secret']='PRIVATE'
        with patch.object(server.bob_problems,'snapshot',return_value=index), \
             patch.object(server.bob_diagnostics,'collect',side_effect=lambda readers:
                 {'observedAt':NOW.isoformat(),'areas':{'problems':readers['problems']()}}):
            report=server.read_diagnostics_for_mcp()
        item=report['areas']['problems']['items'][0]
        self.assertEqual(item['repairFlow'],VALUE)
        self.assertNotIn('PRIVATE',str(report))

    def test_diagnostic_projection_rejects_invalid_nested_claim(self):
        for value in (None, [], dict(VALUE,owner='outsider'),dict(VALUE,phase='verified')):
            self.assertNotIn('repairFlow',flow.diagnostic_item({'repairFlow':value},now=NOW.timestamp()))


if __name__ == '__main__':
    unittest.main()
