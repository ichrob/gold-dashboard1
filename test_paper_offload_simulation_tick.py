import json
import subprocess
import sys
import unittest
from pathlib import Path

import confirmed_scenario_shadow as shadow
import independent_intraday_paper as paper
from paper_offload_entry_pilot import digest
from paper_offload_simulation_tick import evaluate
from test_independent_intraday_paper import NOW, fixture, next_spot


class PortableSimulationTests(unittest.TestCase):
    def test_two_processes_resume_identically_to_local_model(self):
        bundle, base_market = fixture()
        for model in (paper, shadow):
            with self.subTest(model=model.VERSION):
                market = dict(base_market)
                profiles = {}
                if model is shadow:
                    market.update(direction="LONG", analysisBarAt=NOW, price=bundle["spots"]["xaus"])
                    profiles = {"profiles": {"sample": dict(capital=1000., exposure=.5,
                                                           blocked=False, observedAt=NOW)}}
                def advance(old, b, now):
                    return model.advance(old, b, market, now, **profiles)
                state = advance(model.seed(NOW-30000), bundle, NOW)
                if model is shadow:
                    self.assertEqual(state["scenarios"], 1)
                for now in (NOW+30000, NOW+60000):
                    bundle_at = next_spot(bundle, now, bundle["spots"]["xaus"] + .1)
                    request = dict(protocol="bob-paper-tick-v1", state=state,
                                   expectedStateDigest=digest(state), bundle=bundle_at,
                                   now=now, market=market, **profiles)
                    proc = subprocess.run([sys.executable, str(Path(__file__).with_name(
                        "paper_offload_simulation_tick.py"))], input=json.dumps(request),
                        text=True, capture_output=True, timeout=10, check=True)
                    observed = json.loads(proc.stdout)
                    self.assertEqual(observed["state"], advance(state, bundle_at, now))
                    self.assertEqual(observed["nextStateDigest"], digest(observed["state"]))
                    self.assertEqual(observed["previousStateDigest"], digest(state))
                    self.assertFalse(observed["persisted"])
                    with self.assertRaises(ValueError):
                        evaluate(dict(request, expectedStateDigest="wrong"))
                    with self.assertRaises(ValueError):
                        evaluate(dict(request, now=state["checkedAt"]))
                    state = observed["state"]
