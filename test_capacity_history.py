from datetime import datetime, timezone
import unittest
from unittest.mock import Mock, patch
import capacity_history as cloud
import storage_budget as budget


class CloudCapacityTests(unittest.TestCase):
    def test_compressed_original_and_missing_slot(self):
        row=(1800,123,{'test':456},{'write':2},{'metric':3},datetime.now(timezone.utc))
        packet=cloud.encode(row)
        self.assertEqual(cloud.unpack(packet),row)
        with patch.object(cloud,'query',return_value=[]):
            with self.assertRaises(ValueError):
                cloud.rows([1800])

    def test_complete_source_does_not_touch_postgres(self):
        conn=Mock()
        slots=list(range(1800,337*1800,1800))
        with patch.dict('os.environ',BOB_SOURCE_D1_TOKEN='test'), patch.object(cloud,'query',return_value=slots), patch.object(cloud,'rows',return_value=[]) as rows:
            self.assertEqual(budget._load_report_samples(conn),[])
        rows.assert_called_once_with(budget._report_sample_slots(slots))
        conn.execute.assert_not_called()
