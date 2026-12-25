"""Bob's offline connector contract lab. Synthetic fixtures, not broker wire format.

Uses Bob's existing degiro_sandbox/PaperAdapter; no broker client, credentials,
database, real price or remote action. Only fixed scenarios are accepted.
"""
from copy import deepcopy
from importlib.metadata import PackageNotFoundError, version
from typing import Literal, get_args

from degiro_sandbox import run as bob_replay

SDK_PIN = "3.0.36"  # matches requirements-degiro.txt at the reviewed Bob revision
Scenario = Literal["target", "stop_gap", "trailing", "stale"]
Profile = Literal["trend800nov", "normal1000nov", "ema3000nov", "noema5000nov",
                  "trend1000dec", "normal1000dec", "early1000dec", "early5m1000nov",
                  "aurum_fixture"]
SCENARIOS, PROFILES = get_args(Scenario), get_args(Profile)

# Synthetic namespaced identifiers cannot be submitted to a broker.
_PRODUCTS = (
    {"fixtureId": "FIXTURE-EUR", "isin": "DE0000000000", "currency": "EUR",
     "direction": "LONG", "venue": "FIXTURE_ONLY"},
    {"fixtureId": "FIXTURE-CHF", "isin": "XXTEST000001", "currency": "CHF",
     "direction": "SHORT", "venue": "FIXTURE_ONLY"},
)


def boundary():
    return {"mode": "OFFLINE_FIXTURE", "synthetic": True, "brokerConnected": False,
            "liveOrdersEnabled": False, "realOrders": 0, "executableQuote": False,
            "productionStrategyExecuted": False, "externalRequests": 0}


def sdk_status():
    """Metadata only. Never import or initialize degiro_connector."""
    try:
        installed = version("degiro-connector")
    except PackageNotFoundError:
        installed = None
    return {"expectedVersion": SDK_PIN, "installedVersion": installed,
            "status": ("PIN_METADATA_PRESENT" if installed == SDK_PIN else
                       "VERSION_MISMATCH" if installed else "NOT_INSTALLED"),
            "runtimeCompatibility": "NOT_TESTED", "fixtureContractOnly": True}


def status():
    return {**boundary(), "sdk": sdk_status(), "scenarios": list(SCENARIOS),
            "profiles": list(PROFILES), "engine": "Bob degiro_sandbox/PaperAdapter",
            "profileScope": "labels-only; no actual strategy runtime or ledgers"}


def catalog():
    return {**boundary(), "products": deepcopy(list(_PRODUCTS)),
            "notice": "Synthetic identities only; no actual product or currency data."}


def map_identity(fixture_id, isin, currency):
    """Fail closed on inconsistent fixture product identity; no currency conversion."""
    if not all(type(x) is str for x in (fixture_id, isin, currency)):
        raise ValueError("Fixture identity must contain strings")
    matches = [p for p in _PRODUCTS
               if (p["fixtureId"], p["isin"], p["currency"]) == (fixture_id, isin, currency)]
    if len(matches) != 1:
        raise ValueError("Exact synthetic identity/currency required")
    return deepcopy(matches[0])


def replay(scenario: Scenario, profile: Profile):
    if scenario not in SCENARIOS or profile not in PROFILES:
        raise ValueError("Only fixed scenarios and profile labels allowed")
    original = bob_replay(scenario)
    journal = original["journal"]
    sim = original["simulation"]
    if (original["brokerConnected"] is not False
            or original["liveOrdersEnabled"] is not False
            or any(r["brokerSubmitted"] is not False for r in journal)
            or original["duplicateRetriesChecked"] != len(journal)
            or sim["live_order_capable"] is not False):
        raise RuntimeError("Unexpected paper-only contract result")
    buys = sum(r["event"]["event"] == "BUY_PAPER" for r in journal)
    sells = sum(r["event"]["event"] == "SELL_PAPER" for r in journal)
    trails = sum(r["event"]["event"] == "TRAIL_PAPER" for r in journal)
    pos = journal[-1]["position"] if journal else 0
    if pos != (sim["position"]["quantity"] if sim["position"] else 0):
        raise RuntimeError("Paper position mismatch")
    mapped = map_identity("FIXTURE-EUR", "DE0000000000", "EUR")
    # Deliberately only expose paper receipts from the existing engine;
    # there is no callable order, check_order or confirm_order operation here.
    return {**boundary(), "profile": profile, "scenario": scenario, "product": mapped,
            "buyPaper": buys, "sellPaper": sells, "trailPaper": trails,
            "openQuantityPaper": pos, "duplicateRetriesChecked": len(journal),
            "journal": journal, "blocked": any(e["event"] == "BLOCKED" for e in sim["events"]),
            "paperEquityEur": sim["equity_eur"], "sdkRuntimeCompatibility": "NOT_TESTED"}


def matrix():
    rows = []
    for profile in PROFILES:
        for scenario in SCENARIOS:
            r = replay(scenario, profile)
            rows.append({k: r[k] for k in ("profile", "scenario", "buyPaper", "sellPaper",
                                            "trailPaper", "blocked", "openQuantityPaper",
                                            "duplicateRetriesChecked", "realOrders")})
    return {**boundary(), "runs": rows, "count": len(rows),
            "scope": "eight classic account labels and one Aurum label; same fixture engine"}
