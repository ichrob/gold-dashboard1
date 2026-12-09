"""Private synchronous entry for the original classic models, with no external I/O."""
import json
from bob_classic_isolated_paper_classic_cloudflare import plan_slot
from bob_classic_isolated_sg_quotes import frozen_fx


def plan(snapshot, observation_json):
    # Only evidence in the exact hashed observation is in scope. plan_slot
    # verifies the digest before evaluating any model. No FX fetch or fallback.
    data = json.loads(observation_json)
    token = frozen_fx.set(data['sample'].get('issuerFx'))
    try:
        return plan_slot(snapshot, observation_json)
    finally:
        frozen_fx.reset(token)
