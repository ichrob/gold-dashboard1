import json
import unittest
from unittest.mock import patch

import bob_diagnostics
import server


class SimulationSourceAdmissionTests(unittest.TestCase):
    def test_failed_window_read_keeps_only_bounded_admission_context(self):
        context = {'_simulationStatusAdmission': {
            'reason':'simulation-preparation-window',
            'reportAdmission': {
                'activeLoads':2, 'capacityTimeouts':1, 'queueFull':3,
                'joiningTimeouts':4, 'activeReportClass':'simulation-status',
                'activeReportAgeSeconds':1.25, 'private':'never-copy'}}}
        failed = server.simulation_source_context({'status':'unavailable'}, context)
        self.assertEqual(failed['reason'], 'simulation-preparation-window')
        self.assertEqual(failed['reportAdmission']['activeLoads'], 2)
        self.assertNotIn('private', json.dumps(failed))

        evidence = bob_diagnostics.simulation_evidence_snapshot(failed)
        self.assertEqual(evidence['reason'], 'simulation-source-unavailable')
        self.assertEqual(evidence['sourceStatus'], 'unavailable')
        self.assertEqual(evidence['sourceReason'], 'simulation-preparation-window')
        self.assertEqual(evidence['reportAdmission']['queueFull'], 3)
        self.assertNotIn('private', json.dumps(evidence))

    def test_observed_source_is_never_replaced_by_window_context(self):
        observed = {'status':'observed', 'accounts':[]}
        self.assertIs(server.simulation_source_context(
            observed, {'_simulationStatusAdmission': {'reportAdmission': {}}}),
            observed)

    def test_overview_reports_admission_without_loading_simulation(self):
        import push_server as push
        import simulation_status_window as window

        handler = object.__new__(push.Handler)
        handler.path = '/status-overview?simulation-status'
        handler.headers = {'X-Bob-Push-Token':'test'}
        admission = {'activeLoads':1, 'capacityTimeouts':0, 'queueFull':0,
                     'joiningTimeouts':0}
        with patch.dict('os.environ', BOB_SOURCE_D1_TOKEN='test'), \
                patch.object(push, 'PUSH_SERVICE_TOKEN', 'test'), \
                patch.object(push.time, 'time', return_value=100), \
                patch.object(window, 'window_start', return_value=50), \
                patch.object(push.status_views, 'lookup') as lookup, \
                patch.object(push.report_admission, 'status',
                             return_value=admission), \
                patch.object(push, 'send_json') as send:
            handler.do_GET()

        lookup.assert_not_called()
        payload = send.call_args.args[2]
        self.assertNotIn('simulation-status', payload)
        self.assertEqual(
            payload['_simulationStatusAdmission']['reportAdmission'], admission)
        self.assertEqual(
            payload['_simulationStatusAdmission']['reason'],
            'simulation-preparation-window')


if __name__ == '__main__':
    unittest.main()
