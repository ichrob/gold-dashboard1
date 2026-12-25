"""Reconcile already-authorized Bob/SnapTrade exports, strictly read-only.

No credentials, network calls, orders, FX conversion or trade approval. The
caller provides the saved cache and product audit privately; these observations
are not live quotes. The two snapshot clocks are intentionally kept separate.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re


def _timestamp(value):
    if not isinstance(value, str) or len(value) > 48:
        raise ValueError("Missing observation time")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("Observation time requires timezone")
    return parsed


def _isin(value):
    if not isinstance(value, str) or re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", value) is None:
        raise ValueError("Invalid ISIN")
    digits = "".join(str(ord(x) - 55) if x.isalpha() else x for x in value)
    total = sum(sum(map(int, str(int(x) * (1 + (i % 2))))) for i, x in enumerate(reversed(digits)))
    if total % 10:
        raise ValueError("Invalid ISIN checksum")
    return value


def _currency(value):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Z]{3}", value) else None


def _index(rows):
    if not isinstance(rows, list) or len(rows) > 1000:
        raise ValueError("Invalid or oversized product observations")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid observation")
        key = _isin(row.get("isin"))
        if key in result:
            raise ValueError("Duplicate product ISIN")
        result[key] = row
    return result


def reconcile(audit, bob, depot):
    if audit.get("readOnly") is not True or bob.get("schema") != "bob-product-observation-v1" or depot.get("schema") != "snaptrade-degiro-positions-v2":
        raise ValueError("Unsupported or non-read-only observation source")
    for obj, key in ((audit, "lastCheckedAt"), (bob, "checkedAt"), (depot, "checkedAt"), (depot, "positionsAt")):
        _timestamp(obj.get(key))
    audit_list = _timestamp(audit.get("listUploadedAt"))
    bob_list = _timestamp(bob.get("listUploadedAt"))
    if audit_list != bob_list:
        raise ValueError("Product lists differ; refresh through existing authorized path")
    if _timestamp(audit["lastCheckedAt"]) < audit_list or _timestamp(bob["checkedAt"]) < bob_list:
        raise ValueError("Product observation predates its list")
    cache, reviewed = _index(bob.get("products")), _index(audit.get("items"))
    products = []
    for key, old in sorted(cache.items()):
        item = reviewed.get(key, {})
        native = _currency(item.get("nativeCurrency"))
        quote = old.get("quote")
        cached_currency = _currency(quote.get("currency")) if isinstance(quote, dict) else None
        conflict = bool(native and cached_currency and native != cached_currency)
        direction = item.get("direction")
        if direction != old.get("direction"):
            direction = None
        products.append({"isin": key, "direction": direction if direction in ("LONG", "SHORT") else None,
                         "auditPresent": bool(item), "currency": None if conflict else native,
                         "currencyEvidence": "CONFLICT" if conflict else "AUDIT_OBSERVATION" if native else "MISSING_NATIVE_CURRENCY",
                         "quoteCurrency": cached_currency, "conditionVerified": False,
                         "executableQuote": False, "tradeApproved": False})
    by_isin = {p["isin"]: p for p in products}
    positions = depot.get("positions")
    if not isinstance(positions, list) or len(positions) > 1000:
        raise ValueError("Invalid or oversized position observations")
    counts = {"exactIsinAndCurrency": 0, "noIsin": 0, "unmatched": 0, "currencyUnconfirmedOrConflict": 0}
    for position in positions:
        if not isinstance(position, dict):
            raise ValueError("Invalid position observation")
        value = position.get("isin")
        if value is None:
            counts["noIsin"] += 1
            continue
        try:
            p = by_isin.get(_isin(value))
        except ValueError:
            p = None
        if p is None:
            counts["unmatched"] += 1
        elif not p["currency"] or _currency(position.get("currency")) != p["currency"]:
            counts["currencyUnconfirmedOrConflict"] += 1
        else:
            counts["exactIsinAndCurrency"] += 1
    return {"schema": "bob-read-evidence-v1", "readOnly": True, "live": False,
            "tradeApproved": False, "realOrders": 0, "externalRequests": 0,
            "listUploadedAt": bob["listUploadedAt"], "bobCheckedAt": bob["checkedAt"],
            "auditCheckedAt": audit["lastCheckedAt"], "depotCheckedAt": depot["checkedAt"],
            "positionsAt": depot["positionsAt"], "products": products,
            "auditOnlyCount": len(reviewed.keys() - cache.keys()), "positions": counts}


def read_export(path):
    """Accept a private explicit local JSON file, never a URL or remote path."""
    with Path(path).open("rb") as handle:
        raw = handle.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Observation export too large")
    data = json.loads(raw)
    return reconcile(data["audit"], data["bob"], data["depot"])


def summary(result):
    counts = {}
    for p in result["products"]:
        key = p["currency"] or p["currencyEvidence"]
        counts[key] = counts.get(key, 0) + 1
    return {**{k: v for k, v in result.items() if k != "products"},
            "productCount": len(result["products"]), "observedCurrencyCounts": counts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", help="Private JSON: audit, bob, depot")
    args = parser.parse_args()
    print(json.dumps(summary(read_export(args.export)), ensure_ascii=False, indent=2))
