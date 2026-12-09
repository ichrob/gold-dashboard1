import json
import unittest
from unittest.mock import patch

import confirmed_scenario_shadow as shadow
import independent_intraday_paper as intraday
from paper_external_input_check import compare
from paper_offload_entry_pilot import digest
from test_paper_offload_cpu_profile import mature_snapshot


class ExternalInputCheck(unittest.TestCase):
    def test_exact_next_state_on_private_input_for_both_models(self):
        for model in (intraday, shadow):
            req = mature_snapshot(model)
            sample = dict(scope="external-paper-comparison-v1", market=req["market"],
                          spots=req["bundle"]["spots"], now=req["now"],
                          barRows={f: [json.dumps(b) for b in rows] for f, rows in
                                   req["bundle"]["history"]["bars_by_tf"].items()})
            state = req["state"]
            with self.assertRaises(ValueError):
                compare(sample, state, "0"*64, req.get("profiles"))
            with patch.object(intraday.timing, "minute_history",
                              wraps=intraday.timing.minute_history) as calls:
                got = compare(sample, state, req["expectedStateDigest"], req.get("profiles"))
            self.assertRegex(got, "^[0-9a-f]{64}$")
            self.assertEqual(digest(state), req["expectedStateDigest"])
            if model is intraday:
                self.assertGreater(calls.call_count, 1)
