import unittest
from unittest.mock import patch
import external_source_cycle as cycle


class SourceCycleTests(unittest.TestCase):
    def test_rehearsal_and_external_slots(self):
        with (patch.object(cycle, '_last_slot', -1), patch.object(cycle, '_state', {'clockSamples':0,'completed':0}),
              patch.object(cycle.repair_supervision, 'render_analysis_enabled') as local,
              patch.object(cycle.market_recovery, 'tick') as retry,
              patch.object(cycle.diagnostic_history, 'health') as journal,
              patch('server.service_health', return_value={'scope':'sample'}) as observe):
            local.return_value = True
            self.assertEqual(cycle.sample(90, 92), 204)
            retry.assert_not_called()
            local.return_value = False
            self.assertEqual(cycle.sample(120, 122), 204)
            self.assertEqual(cycle.sample(120, 125), 204)
            self.assertEqual(cycle.sample(120, 151), 400)
            self.assertEqual(cycle.sample(180, 158), 400)
            self.assertEqual(cycle.sample(152, 153), 400)
            retry.assert_called_once_with()
            observe.assert_called_once_with(record_repair=False)
            journal.assert_called_once_with({'scope':'sample'})
            self.assertEqual(cycle.status()['completed'], 1)
