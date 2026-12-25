"""Fixed, local, non-broker contract shared by the Bob offline test components."""
import hashlib
from typing import Literal

from degiro_sandbox import PaperAdapter

Outcome = Literal["FILLED", "REJECTED", "CANCELLED", "UNKNOWN", "OPEN"]
OUTCOMES = ("FILLED", "REJECTED", "CANCELLED", "UNKNOWN", "OPEN")
PREPARATION = "BOB_OFFLINE_V1|FIXTURE-LOCAL-BUDGET|EUR|BUY_PAPER|1|407|500|93|FEES_NOT_MODELED"
KEY = "shared_offline_order_v1"


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def prepare():
    return {"contract": PREPARATION, "sha256": digest(PREPARATION),
            "product": "FIXTURE-LOCAL-BUDGET", "currency": "EUR",
            "quantity": 1, "limitMinor": 407, "budgetMinor": 500,
            "remainingBeforeFeesMinor": 93, "feesModeled": False,
            "mode": "OFFLINE_FIXTURE", "realOrders": 0}


def review(contract, checksum):
    return (type(contract) is str and type(checksum) is str
            and contract == PREPARATION and checksum == digest(PREPARATION))


def proof(outcome, local_click=True):
    """Only emit a deterministic paper proof; no real receipt or reusable authorization."""
    if type(outcome) is not str or outcome not in OUTCOMES or local_click is not True:
        raise ValueError("Fixed offline observation only")
    filled = int(outcome == "FILLED")
    return f"{PREPARATION}|LOCAL_CLICK=1|OBSERVED_PAPER={outcome}|FILLED={filled}|REAL_ORDERS=0"


def run(outcome: Outcome = "FILLED"):
    """Replay a fresh isolated paper case; no account or retained order state."""
    prep = prepare()
    if not review(prep["contract"], prep["sha256"]):
        raise RuntimeError("Offline preparation failed")
    receipt = proof(outcome)
    # In this fixed example only a synthetic FILLED observation creates a paper position.
    adapter = PaperAdapter()
    if outcome == "FILLED":
        event = {"event": "BUY_PAPER", "quantity": 1, "price_eur": 4.07, "stop_eur": 3.50}
        first = adapter.dispatch("fixed-local-budget-v1", event)
        if adapter.dispatch("fixed-local-budget-v1", event) != first or len(adapter.journal) != 1:
            raise RuntimeError("Duplicate paper execution")
    return {**prep, "paperClickCount": 1, "paperOutcome": outcome,
            "paperFilledQuantity": adapter.position, "paperJournalCount": len(adapter.journal),
            "proof": receipt, "proofSha256": digest(receipt),
            "brokerConnected": False, "realOrderStatus": "NOT_OBSERVED",
            "externalRequests": 0}
