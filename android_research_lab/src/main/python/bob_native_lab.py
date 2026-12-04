"""Synthetic lab entry point; no production dispatch, storage or credentials."""
import json
from datetime import datetime

import gold_research_offline_core as core
import gold_research_center as center


def calculate_fixture(payload):
    value = json.loads(payload)
    if set(value) != {"raw", "previous", "now"}:
        raise ValueError("unexpected fixture")
    report = core.compute(value["raw"], value["previous"],
                          now=datetime.fromisoformat(value["now"]))
    return center.canonical(report).decode("utf-8")
