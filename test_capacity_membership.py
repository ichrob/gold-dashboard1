import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import capacity_history as cap


class CapacityMembershipTests(unittest.TestCase):
    def test_exact_boolean_without_full_list(self):
        for stored in (True, False):
            with patch.object(cap, 'query', return_value=stored) as query:
                self.assertIs(cap.stored_slot(3600), stored)
                query.assert_called_once_with('contains', slot=3600)

    def test_old_worker_fallback_only_on_400(self):
        with patch.object(cap, 'query', side_effect=[
            HTTPError('url', 400, 'old worker', None, None), [1800, 3600]
        ]) as query:
            self.assertTrue(cap.stored_slot(3600))
            self.assertEqual(query.call_count, 2)
            query.assert_called_with('slots')
        for status in (401, 403, 429, 500, 503):
            with patch.object(cap, 'query', side_effect=HTTPError('url', status, 'error', None, None)) as query:
                with self.assertRaises(HTTPError):
                    cap.stored_slot(3600)
                query.assert_called_once()

    def test_invalid_response_does_not_imply_absence(self):
        for value in (None, 0, 1, [], {}, 'false'):
            with patch.object(cap, 'query', return_value=value) as query:
                with self.assertRaises(ValueError):
                    cap.stored_slot(3600)
                query.assert_called_once()


if __name__ == '__main__':
    unittest.main()
