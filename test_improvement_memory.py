"""Regressions for the background-only trial projection and paired bootstrap."""
import unittest
import improvement_assessment as assessment
import improvement_tracker as tracker
from test_improvement_assessment import trial_rows, review


class BackgroundTrials(unittest.TestCase):
    def test_projection_and_short_reads(self):
        original = trial_rows()
        for _, _, payload, _ in original:
            payload.update(ready=True, valid=True, adx=22, at=123, extra='unused')
            payload['evidence']['context']['extra'] = 'unused'
        class Cursor:
            def __init__(self):
                self.rows = list(original)
            def fetchmany(self, size):
                if size != 8:
                    raise AssertionError(size)
                chunk, self.rows = self.rows[:3], self.rows[3:]
                return chunk
        projected = tracker._background_trials(tracker._trial_batches(Cursor()))
        self.assertEqual(len(original), len(projected))
        self.assertEqual(review(original), review(projected))
        self.assertEqual(set(projected[0][2]), {'cohort','ready','valid','adx','at','evidence'})
        self.assertNotIn('extra', projected[0][2]['evidence']['context'])
        self.assertIn('extra', original[0][2]['evidence']['context'])

    def test_paired_draw_matches_individual_estimates(self):
        for count in (0, 95, 100):
            rows = trial_rows()[:count]
            self.assertEqual(assessment._intervals(rows, (0,1)),
                             [assessment.interval(rows,i) for i in (0,1)])
