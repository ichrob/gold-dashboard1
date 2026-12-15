"""Private, fail-closed audit of the ACTIVE screenshot product universe.

Runs alongside existing paper quote refreshes. Never queries DEGIRO, makes
orders, promotes research quotes to execution, or replaces screenshot lists.
All per-ISIN details stay in the authenticated private database/API.
"""
import json
import hashlib
import math
import re
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from product_quotes import valid_isin

ZURICH = ZoneInfo("Europe/Zurich")
QUOTE_MAX_MS = 90_000
BARRIER_MAX_MS = 8 * 3_600_000
REPORT_MAX_MS = 180_000
CODES = {
    "identity": "Produktidentität beim Emittenten fehlt oder ist widersprüchlich",
    "list-identity": "ISIN-Bestätigung der gespeicherten Produktliste fehlt; Emittentennachweis wird separat geprüft",
    "direction": "Richtung nicht übereinstimmend bestätigt",
    "underlying": "Gold-Spot-Basiswert nicht bestätigt",
    "currency": "Produktwährung fehlt, ist nicht unterstützt oder widerspricht der Produktliste",
    "factor": "Faktorprodukt ausgeschlossen",
    "future": "Anderer Basiswert/Future-Kontrakt: nicht als Spotprodukt freigegeben",
    "venue": "Handelsplatzbeleg ist für Analyse und Papiersimulation optional. Swiss DOTS-Kurse sind keine DEGIRO-Ausführungskurse.",
    "terminated": "Produkt vom Emittenten als beendet gemeldet",
    "source-status-conflict": "Quellenkonflikt: comdirect meldet Knock-out/inaktiv, SG bestätigt den Endstatus nicht. Laufende Kurs-/Hebelnachweise bleiben bis zur Klärung ungültig; keine Handelsfreigabe.",
    "quote": "Belegtes Geld-/Briefpaar aus Produkt- oder Ersatzquelle fehlt; Chartwerte bleiben separat",
    "quote-time": "Originalzeit des Geld-/Briefpaares fehlt oder ist veraltet",
    "leverage": "Emittentenhebel fehlt",
    "leverage-time": "Aktueller Zeitnachweis für Originalhebel, gemeinsamen Quellenbezug oder gültige Hebelberechnung fehlt",
    "ko": "KO-Schwelle fehlt",
    "ko-time": "KO-Gültigkeitsnachweis fehlt oder ist älter als acht Stunden",
    "strike": "Basispreis fehlt",
    "ratio": "Bezugsverhältnis fehlt",
    "maturity": "Laufzeit oder ausdrücklich unbegrenzte Laufzeit fehlt",
    "market-closed": "Emittentenhandel momentan geschlossen",
    "market-status": "Handelsstatus vom Emittenten nicht bestätigt",
}


def _positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _time_ms(value):
    if type(value) in (int, float) and math.isfinite(value) and value > 1_600_000_000_000:
        return value
    if not isinstance(value, str):
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return d.timestamp() * 1000 if d.tzinfo is not None else None
    except ValueError:
        return None


def _recent(value, now_ms, max_age):
    t = _time_ms(value)
    return t is not None and 0 <= now_ms - t <= max_age



def _observed_prices(quote, isin, now_ms):
    """Read-only provenance. Independent bid/ask clocks, never an execution feed."""
    observations = []
    quote = quote if isinstance(quote, dict) else {}
    variants = [
        ("Produktquelle", quote),
        ("SG-Chart", quote.get("nativeChartEvidence") or quote.get("chartEvidence")),
        ("Vorhandene Vergleichsquelle", quote.get("secondaryQuote")),
        ("Dritte Quelle", quote.get("thirdQuote")),
    ]
    seen = set()
    for label, row in variants:
        if not isinstance(row, dict):
            continue
        if label == "Produktquelle" and quote.get("found") is not True:
            continue
        # The issuer chart has one genuine chart-point clock for both plotted
        # values; it is NOT independent bid- and ask-execution evidence.
        chart = label == "SG-Chart"
        bid_at = row.get("pointAt") if chart else row.get("bidAt")
        ask_at = row.get("pointAt") if chart else row.get("askAt")
        bid, ask = row.get("bid"), row.get("ask")
        if not (_positive(bid) and _positive(ask) and ask >= bid):
            continue
        bts, ats = _time_ms(bid_at), _time_ms(ask_at)
        if bts is None or ats is None or bts > now_ms + 5000 or ats > now_ms + 5000:
            continue
        source = "SG · datierter Chartpunkt" if chart else str(row.get("source") or quote.get("source") or "Unbekannt")[:90]
        currency = row.get("currency") or quote.get("currency") or (quote.get("metadata") or {}).get("currency")
        if currency not in ("EUR", "CHF"):
            continue
        key = (source, currency, bid, ask, bts, ats)
        if key in seen:
            continue
        seen.add(key)
        observations.append({
            "label": label, "source": source, "currency": currency,
            "bid": bid, "ask": ask, "bidAt": bid_at, "askAt": ask_at,
            "ageSeconds": round(max(now_ms - bts, now_ms - ats) / 1000, 1),
            "current": _recent(bid_at, now_ms, QUOTE_MAX_MS)
                       and _recent(ask_at, now_ms, QUOTE_MAX_MS),
            "isinBound": row.get("isin") == isin if label in ("Vorhandene Vergleichsquelle", "Dritte Quelle") else
                         quote.get("isin") == isin and quote.get("productVerified") is True,
            "venue": str(row.get("venue") or row.get("exchange") or "")[:80],
            "upstream": row.get("upstream") or ("SG" if chart else None),
            "researchOnly": True, "degiroExecutable": False,
            "note": ("Ein SG-Chartpunkt ist keine handelbare Geld-/Briefquote."
                     if chart else "Börsen-/Anbieterkurs ist kein verbindlicher DEGIRO-Ausführungskurs."),
        })
    return observations


def _market_cross_check(observations):
    """Read-only, synchronous issuer/secondary-market price plausibility test.

    No DEGIRO login, no order, no actual DEGIRO executable quote.
    """
    result = dict(status="unverified", checked=False, degiroExecutable=False,
                  brokerConnected=False, deviationPct=None, reasons=[])
    primary = next((x for x in observations if x["label"] == "Produktquelle"
                    and x["isinBound"]), None)
    if primary is None:
        primary = next((x for x in observations if x["label"] == "SG-Chart"
                        and x["isinBound"]), None)
    secondary = next((x for x in observations if x["label"] == "Vorhandene Vergleichsquelle"), None)
    if primary is None or secondary is None:
        result["reasons"].append("Kein zweites zeitlich belegtes Kurspaar. DEGIRO-Ausführung ohne Brokerdaten nicht nachweisbar.")
        return result
    if not secondary["isinBound"]:
        result["reasons"].append("Vergleichsquelle ist nicht durch eigene ISIN eindeutig gebunden.")
    if not secondary["venue"]:
        result["reasons"].append("Handelsplatz der Vergleichsquelle fehlt.")
    if primary["source"] == secondary["source"]:
        result["reasons"].append("Quellen sind nicht unabhängig.")
    if secondary.get("upstream") in ("SG", "BNP") and (primary.get("upstream") == secondary["upstream"] or secondary["upstream"] in primary["source"]):
        result["reasons"].append("Zwei Abrufwege, aber derselbe "+secondary["upstream"]+"-Kursgeber; keine unabhängige Preisbestätigung.")
    if primary["currency"] != secondary["currency"]:
        result["reasons"].append("Unterschiedliche Währungen; datierte Umrechnung fehlt.")
    if not primary["current"] or not secondary["current"]:
        result["reasons"].append("Mindestens ein Kurs älter als 90 Sekunden.")
    if result["reasons"]:
        return result
    stamps = [_time_ms(x[k]) for x in (primary, secondary) for k in ("bidAt", "askAt")]
    if any(x is None for x in stamps) or max(stamps)-min(stamps) > 30_000:
        result["reasons"].append("Kurszeiten der Quellen liegen mehr als 30 Sekunden auseinander.")
        return result
    primary_mid = (primary["bid"]+primary["ask"])/2
    secondary_mid = (secondary["bid"]+secondary["ask"])/2
    pct = abs(secondary_mid-primary_mid)/primary_mid*100
    result.update(checked=True, status="outlier" if pct > 1 else "price-comparable",
                  deviationPct=round(pct, 4), sourceA=primary["source"],
                  sourceB=secondary["source"], currency=primary["currency"],
                  venue=secondary["venue"], timeSkewSeconds=round((max(stamps)-min(stamps))/1000, 1))
    result["reasons"].append(
        ("Preisabweichung über 1 %; Börsenplatz und Kursart genauer prüfen."
         if pct > 1 else "Zeitnaher Quellenvergleich gelungen.")
        + " Keine Bestätigung eines ausführbaren DEGIRO-Kurses.")
    return result


def _research_links(isin):
    """Only identity-verified destination URLs; links never run a crawler."""
    # Exact product destinations have been matched to their ISIN/WKN on the
    # public page. Read-only, user-opened comparisons: never scrape or copy
    # portal quotes, gearing, issuer KO status or execution permission.
    # Only URLs are surfaced. No automated request, quote import, calculated
    # gearing, issuer termination or broker execution approval is authorized.
    pages = {
        "DE000FG7N6Z2": "https://www.onvista.de/derivate/Knock-Outs/341942224-FG7N6Z-DE000FG7N6Z2",
        "DE000SX7PE74": "https://www.onvista.de/derivate/Knock-Outs/295895658-SX7PE7-DE000SX7PE74",
        "DE000FB084D1": "https://www.onvista.de/derivate/Knock-Outs/346082244-FB084D-DE000FB084D1",
        "DE000FB1FU59": "https://www.onvista.de/derivate/Knock-Outs/346690684-FB1FU5-DE000FB1FU59",
    }
    url = pages.get(isin)
    if url is None:
        return []
    return [{
        "name": "Onvista – SG OTC / Frankfurt / Stuttgart",
        "url": url,
        "mode": "manual-only",
        "note": (
            "Nur manueller Vergleich: exakte ISIN, Originalzeit, Status, "
            "Geld/Brief, Hebel und Handelsplatz vor Ort prüfen. "
            "Ein Portal-Suchindex oder ein Goldkurs unter der KO-Barriere "
            "beweist keinen Emittenten-Knock-out. "
            "Automatische Onvista-Abfragen sind ohne schriftliche "
            "Anbietergenehmigung gesperrt."
        ),
    }]


def _dated_barrier(quote, metadata, now_ms):
    """Source-specific effective date PLUS recent issuer recheck, never receipt alone."""
    term = (quote.get("conditions") or {}).get("ko") or {}
    if not isinstance(term, dict):
        term = {}
    if any(term.get(k) for k in ('conflict', 'revoked', 'ocrCorrection')):
        return False
    # Same declared-series policy used by the product cards, with the original
    # observation time and exact eight-hour expiry, not the latest request time.
    series = term.get('validitySeries') or {}
    if (quote.get('productVerified') is True and _positive(term.get('value'))
            and not any(term.get(k) for k in ('at', 'dateText', 'sourceTimeRaw'))
            and series.get('policy') == 'declared-series-v1'
            and series.get('origin') == 'automatic'
            and series.get('isin') == quote.get('isin')
            and term.get('source') and series.get('source') == term['source']
            and (metadata.get('ko') is None or metadata['ko'] == term['value'])):
        age = now_ms - (_time_ms(series.get('observedAt')) or 0)
        return 0 <= age < BARRIER_MAX_MS
    checked = quote.get("termsCheckedAt") or quote.get("checkedAt")
    if not _recent(checked, now_ms, BARRIER_MAX_MS):
        return False
    # A verified source-specific effective calendar date can be safely reused
    # for the user's eight-hour re-verification policy.
    today = datetime.fromtimestamp(now_ms/1000, ZURICH).date()
    raw = metadata.get("termsDate") if metadata.get("termsDated") is True else None
    if raw:
        try:
            if datetime.fromisoformat(str(raw)[:10]).date() == today:
                return True
        except ValueError:
            pass
    if term.get("conditionVerified") is True and _recent(term.get("at") or term.get("reviewedAt"), now_ms, BARRIER_MAX_MS):
        return True
    if metadata.get("termsFixed") is True and quote.get("productVerified") is True:
        # Fixed-contract verification still expires after 8h of rechecks.
        return True
    return False


def _condition_value(quote, key, now_ms):
    """Use verified field-local fallback evidence without rewriting metadata."""
    item = (quote.get('conditions') or {}).get(key) or {}
    if (quote.get('productVerified') is not True or not isinstance(item, dict)
            or not item.get('source')
            or any(item.get(k) for k in ('conflict', 'revoked', 'ocrCorrection'))
            or not _recent(item.get('reviewedAt'), now_ms, BARRIER_MAX_MS)):
        return None
    if item.get('conditionVerified') is not True:
        series = item.get('validitySeries') or {}
        if (key not in ('strike', 'ko') or any(item.get(k) for k in ('at', 'dateText', 'sourceTimeRaw'))
                or series.get('policy') != 'declared-series-v1' or series.get('origin') != 'automatic'
                or series.get('isin') != quote.get('isin') or series.get('source') != item['source']
                or not 0 <= now_ms - (_time_ms(series.get('observedAt')) or 0) < BARRIER_MAX_MS):
            return None
    return item.get('value')


def _term_time_evidence(quote, key, now_ms):
    """Expose the accepted series basis without inventing an issuer date."""
    condition = (quote.get('conditions') or {}).get(key) or {}
    out = {name: condition[name] for name in
           ('value', 'source', 'at', 'dateText', 'sourceTimeRaw', 'sourceField',
            'reviewedAt', 'conditionVerified', 'validityUnconfirmed') if name in condition}
    series = condition.get('validitySeries') or {}
    accepted = (condition.get('validityUnconfirmed') is True
                and _condition_value(quote, key, now_ms) is not None
                and (key != 'ko' or _dated_barrier(quote, quote.get('metadata') or {}, now_ms)))
    if accepted:
        observed = _time_ms(series.get('observedAt'))
        if observed is not None:
            out.update(validityBasis='declared-series-v1', policyAccepted=True,
                       policyObservedAt=series['observedAt'],
                       policyValidUntil=datetime.fromtimestamp(
                           (observed + BARRIER_MAX_MS)/1000, timezone.utc).isoformat())
    return out


def _backup_pair(quote, isin, now_ms):
    """A dated issuer LiveTrading pair supplies data, never DEGIRO execution."""
    from swissquote_quotes import current_pair
    swiss = current_pair(quote, datetime.fromtimestamp(now_ms/1000, timezone.utc))
    if quote.get('isin') == isin and swiss:
        return swiss
    from comdirect_quotes import matches_primary
    row = quote.get('secondaryQuote') or {}
    meta = quote.get('metadata') or {}
    backup = quote.get('comdirectFieldsBackup') or {}
    if (quote.get('isin') != isin or quote.get('productVerified') is not True
            or quote.get('sourceDisabled') or meta.get('status') != 1
            or backup.get('state') == 'inactive'
            or set(backup.get('conflicts') or []) & {'direction', 'currency', 'underlying'}
            or not matches_primary(quote, row)
            or row.get('isin') != isin
            or row.get('priceKind') != 'market-observation' or row.get('delayed')
            or row.get('isExecutableQuote') is not False
            or row.get('degiroExecutable') is not False
            or not _positive(row.get('bid')) or not _positive(row.get('ask'))
            or row['ask'] < row['bid']
            or row.get('bidAt') != row.get('askAt')
            or not _recent(row.get('bidAt'), now_ms, QUOTE_MAX_MS)):
        return None
    return row


def _shared_leverage(quote, isin, now_ms):
    """Accept the same verified observation series as the product cards."""
    ref = quote.get("issuerLeverageReference") or {}
    ctx = quote.get("sharedTimeContext") or {}
    obs = (quote.get("sharedValueObservations") or {}).get("Referenzhebel") or {}
    chart = quote.get("nativeChartEvidence") or quote.get("chartEvidence") or {}
    at = ctx.get("at")
    if (quote.get("isin") != isin or quote.get("productVerified") is not True
            or (quote.get("metadata") or {}).get("status") != 1
            or ctx.get("kind") != "issuer-collection" or ctx.get("isin") != isin
            or not at or at != chart.get("pointAt") or at != ref.get("sharedContextAt")
            or "Referenzhebel" not in (ctx.get("fields") or [])
            or obs.get("isin") != isin or obs.get("contextAt") != at
            or not _positive(ref.get("value")) or obs.get("value") != ref["value"]
            or ref.get("dated") is not False or ref.get("eligible") is not False):
        return None
    # Never override a contradictory separately published source timestamp.
    if ref.get("sourceAt") is not None and not _recent(ref["sourceAt"], now_ms, QUOTE_MAX_MS):
        return None
    return {"value": ref["value"], "at": at,
            "current": _recent(at, now_ms, 300_000),
            "kind": "shared-issuer-observation", "researchOnly": True}


def _confirmed_constant_leverage_label(product):
    """Use only the exact current DEGIRO source-row identity and title.

    Caller must independently establish a successfully synced original list;
    this is never issuer verification or proof of a tradable KO product.
    """
    return (isinstance(product, dict)
            and product.get("isin") == "DE000PK778A1"
            and (product.get("productDirection") or product.get("direction")) == "SHORT"
            and re.search(r"\bconstant\s+leverage\b",
                          str(product.get("name") or ""), re.I) is not None)


def examine(product, quote, now_ms, list_uploaded_at=None, confirmed_list_factor=False):
    """Return diagnostic evidence, not a new eligibility verdict."""
    isin = str(product.get("isin") or "").upper()
    direction = product.get("productDirection") or product.get("direction")
    quote = quote if isinstance(quote, dict) else {}
    metadata = quote.get("metadata") if isinstance(quote.get("metadata"), dict) else {}
    # Preserve the provider of a failed issuer lookup. A comdirect terms page
    # can be paired with a failed BNP quote request, or with SG discovery and
    # a subsequent BNP failure. Neither is automatically an SG HTTP error.
    issuer_research = quote.get("issuerResearch")
    issuer_research = issuer_research if isinstance(issuer_research, dict) else {}
    issuer_attempt = (issuer_research if issuer_research.get("source") else quote)
    issuer_name = str(issuer_attempt.get("source") or "")
    failure_provider = ("SG" if issuer_name.startswith(("SG", "Société Générale"))
                        else "BNP" if issuer_name.startswith("BNP Paribas") else None)
    failure_code = str(issuer_attempt.get("quoteFailureCode")
                       or issuer_attempt.get("sourceFailureCode") or "")[:60] or None
    sg_discovery = issuer_attempt.get("sgDiscovery") or quote.get("sgDiscovery")
    sg_discovery = sg_discovery if isinstance(sg_discovery, dict) else {}
    sg_failure_code = failure_code if failure_provider == "SG" else None
    # The issuer may be nested when a portal supplies the visible metadata.
    # Report only the fixed stages of the original SG attempt.
    sg_stage = issuer_attempt.get("lastSourceFailureStage") if failure_provider == "SG" else None
    if sg_stage not in ("identity", "properties", "dated-quotes"):
        sg_stage = None
    if sg_failure_code is None and sg_discovery.get("attempted") is True:
        sg_failure_code = str(sg_discovery.get("failureCode") or "")[:60] or None
    missing = []
    verified = quote.get("isin") == isin and quote.get("productVerified") is True
    # SG's verified factor response intentionally has no live quote/term fields.
    # Accept its existing productType spelling as well as the canonical type;
    # an excluded factor is not fifteen independent missing-data incidents.
    # Exact public issuer identification also excludes a factor even
    # when the ordinary quote adapter cannot parse the future-based instrument.
    # BNP's official product details: derivate.bnpparibas.com/product-details/DE000PU0D101/
    # This is identity/type evidence ONLY, never a fresh bid/ask or KO record.
    sg_factor = isin == 'DE000FG9V0X8'
    official_factor = sg_factor or isin == 'DE000PU0D101'
    list_factor = (confirmed_list_factor is True
                   and _confirmed_constant_leverage_label(product))
    issuer_factor = verified and 'FACTOR' in (metadata.get('type'), metadata.get('productType'))
    if issuer_factor or official_factor or list_factor:
        return dict(isin=isin, direction=direction, state='excluded-factor', excluded=True,
            missing=['factor'], messages=[CODES['factor']],
            source=('Société Générale · offizieller Faktor-12-Produktnachweis' if sg_factor
                    else 'BNP Paribas · offizieller Faktor-15-Produktnachweis' if official_factor
                    else 'DEGIRO-Goldliste · Constant Leverage (Originalzeile)'
                    if list_factor else str(quote.get('source') or 'Emittent')[:80]),
            sourceStatusEvidence=dict(issuerVerified=verified, issuerProductType='FACTOR',
                issuerStatus=metadata.get('status'),
                officialReference=('https://www.sg-zertifikate.de/product-details/fg9v0x' if sg_factor
                    else 'https://derivate.bnpparibas.com/product-details/DE000PU0D101/'
                    if official_factor else None)),
            timeEvidence=dict(missing=[], leverageBasis='unavailable', terms={}),
            quoteSourceAt=None, leverageSourceAt=None, issuerLeverageObservation=None,
            leverageObservation=None, sourceObservations=[],
            dataQuoteSource=None, dataQuoteKind=None,
            identityEvidence=('public-issuer-factor-exclusion' if official_factor and not verified
                              else 'list-confirmed-factor-exclusion' if list_factor and not verified
                              else 'issuer-confirmed-excluded'),
            tradeApproved=False, degiroVerified=False,
            autoRecovery='Faktorprodukt ausgeschlossen; keine laufenden Kurs-, Hebel- oder KO-Nachweise erforderlich.')
    snapshot = product.get('snapshot') or {}
    identity_matches = (valid_isin(isin) and verified
        and direction in ('LONG', 'SHORT')
        and (quote.get('direction') or metadata.get('direction')) == direction
        and (not snapshot.get('isin') or snapshot['isin'] == isin)
        and (not snapshot.get('direction') or snapshot['direction'] == direction)
        and (not product.get('currency') or product['currency'] ==
             (metadata.get('currency') or quote.get('currency'))))
    # Apply the same broker-display requirement to every verified Swiss DOTS
    # product, including newly discovered ISINs. Issuer availability alone
    # cannot establish availability at DEGIRO.
    swiss_dots = (
        verified
        and metadata.get("issuerExchangeCode") == "CBSW"
        and metadata.get("currency") == "CHF"
    )
    from broker_venue_evidence import assessment as venue_assessment
    broker_venue = product.get('brokerVenueEvidence')
    # A listing screenshot remains evidence even when the issuer lookup fails.
    venue_status = venue_assessment(product, product.get('currency') or metadata.get('currency'), now_ms)
    has_broker_venue = valid_isin(isin) and venue_status['current']
    broker_identity_matches = (has_broker_venue
        and isinstance(broker_venue, dict)
        and broker_venue.get('isin') == isin
        and bool(list_uploaded_at)
        and broker_venue.get('listUploadedAt') == list_uploaded_at)
    # The current DEGIRO listing evidence is an exact, list-generation-bound
    # ISIN confirmation even when the issuer source is temporarily unavailable.
    # It proves listing identity only: issuer fields and trade approval remain
    # independently fail-closed below.
    if not valid_isin(isin) or not (
            product.get('isinConfirmed') or identity_matches or broker_identity_matches):
        missing.append('list-identity')
    # A DEGIRO venue screenshot is OPTIONAL for analysis and paper studies.
    # Absence must not appear as a missing product term or block a study.
    # This does NOT establish account-level execution approval.
    if not verified:
        missing.append("identity") if "identity" not in missing else None
    if direction not in ("LONG", "SHORT") or metadata.get("direction", quote.get("direction")) != direction:
        missing.append("direction")
    if metadata.get("type") == "FACTOR":
        missing.append("factor")
    status = metadata.get("status")
    terminated = verified and ((type(status) is int and bool(status & (2 | 8 | 16 | 32))) or quote.get("terminated") is True)
    # A terminal quote status alone does not establish *why* a product ended.
    # Use only an exact, issuer-dated knockout record. This is irreversible
    # lifecycle evidence, never a live price, issuer quote clock or order.
    terminal_proof = quote.get("terminalEvidence")
    terminal_proof = terminal_proof if isinstance(terminal_proof, dict) else {}
    from public_product_terms import TERMINAL
    immutable_issuer_record = TERMINAL.get(isin, {})
    issuer_knockout = (terminated and terminal_proof.get("isin") == isin
        and terminal_proof.get("status") == "knocked_out"
        and immutable_issuer_record.get("status") == "knocked_out"
        and terminal_proof.get("confirmedOn") == immutable_issuer_record.get("confirmedOn")
        and terminal_proof.get("sourceUrl") == immutable_issuer_record.get("sourceUrl")
        and metadata.get("direction") == direction
        and metadata.get("underlyingType") == "SPOT"
        and metadata.get("underlying") == "XAU/USD"
        and metadata.get("currency") == "EUR"
        and (not product.get("currency") or product["currency"] == "EUR"))
    # A portal's confirmed full product identity is useful status evidence,
    # but only the issuer can confirm the issuer's terminal status. Do not
    # confuse 'Knock Out erreicht: Ja' with an ordinary transient quote outage.
    fallback_fields = quote.get("comdirectFieldsBackup") or {}
    secondary_inactive = (verified and not terminated and status == 1
                          and fallback_fields.get("state") == "inactive"
                          and fallback_fields.get("isin") == isin
                          and fallback_fields.get("inactive") is True)
    if terminated:
        missing.append("terminated")
    elif secondary_inactive:
        missing.append("source-status-conflict")
    if metadata.get("underlyingType") == "FUTURE":
        missing.append("future")
    if (metadata.get("underlyingType") != "SPOT" or
            metadata.get("underlying") not in ("XAU/USD", "Gold", "Gold Spot")):
        missing.append("underlying")
    # Product identity uses the native contract currency, never a converted
    # analysis quote. Both supported currencies can have complete data proofs.
    native_currency = metadata.get("currency") or quote.get("currency")
    if native_currency not in ("EUR", "CHF") or (product.get("currency") and product["currency"] != native_currency):
        missing.append("currency")
    quote_ok = (verified and quote.get("found") is True and
                quote.get("priceKind") not in ("calculated", "issuer-chart") and
                quote.get("isExecutableQuote") is not False and
                _positive(quote.get("bid")) and _positive(quote.get("ask")) and
                quote["ask"] >= quote["bid"])
    primary_current = quote_ok and all(_recent(quote.get(k), now_ms, QUOTE_MAX_MS)
                                       for k in ('bidAt', 'askAt'))
    backup_pair = _backup_pair(quote, isin, now_ms) if not primary_current else None
    if not quote_ok and not backup_pair:
        missing.append("quote")
    # Do not use quoteAt as a substitute for independent bid/ask stamps.
    data_pair = backup_pair or quote
    quote_times = (data_pair.get("bidAt"), data_pair.get("askAt"))
    if not all(_recent(at, now_ms, QUOTE_MAX_MS) for at in quote_times):
        missing.append("quote-time")
    from leverage_backup import current_evidence, historical_reference
    checked_time = datetime.fromtimestamp(now_ms/1000, timezone.utc)
    calculated_leverage = current_evidence(quote, checked_time) if verified else None
    # An old original/derived value is research metadata, not a cure for an
    # absent original leverage time. On Sunday retain its source date instead
    # of treating closed-market quotes as broken or re-stamping Friday.
    historical_leverage = historical_reference(quote, checked_time) if verified else None
    shared_leverage = _shared_leverage(quote, isin, now_ms) if verified else None
    # Bob's calculated gearing may carry a model-input timestamp in leverageAt.
    # That timestamp is NOT the issuer's original leverage clock.
    issuer_leverage_at = quote.get("leverageAt") if quote.get("leverageEstimated") is not True else None
    if not _positive(quote.get("leverage")) and not shared_leverage and not calculated_leverage:
        missing.append("leverage")
    if not _recent(issuer_leverage_at, now_ms, QUOTE_MAX_MS) and not (
            shared_leverage and shared_leverage["current"]) and not calculated_leverage:
        missing.append("leverage-time")
    if not _positive(metadata.get("ko") or quote.get("ko") or _condition_value(quote, 'ko', now_ms)):
        missing.append("ko")
    if not _dated_barrier(quote, metadata, now_ms):
        missing.append("ko-time")
    if not _positive(metadata.get("strike") or metadata.get("basisPrice") or quote.get("basisPrice")
                     or _condition_value(quote, 'strike', now_ms)):
        missing.append("strike")
    if not _positive(metadata.get("ratio") or quote.get("ratio") or _condition_value(quote, 'ratio', now_ms)):
        missing.append("ratio")
    # SG direct publishes verified contract fields in conditions, not metadata.
    # Require the same product, provenance and a recent verification; a bare
    # value or a contradicted/revoked condition is not evidence.
    maturity = (quote.get("conditions") or {}).get("maturity") or {}
    maturity_ok = (verified and isinstance(maturity, dict)
        and maturity.get("conditionVerified") is True and bool(maturity.get("source"))
        and not any(maturity.get(key) for key in ("conflict", "revoked", "ocrCorrection"))
        and isinstance(maturity.get("value"), str) and bool(maturity["value"].strip())
        and _recent(maturity.get("reviewedAt"), now_ms, BARRIER_MAX_MS))
    if not maturity_ok and not (metadata.get("termsFixed") and (metadata.get("maturity") or metadata.get("expiry"))) and not (
            metadata.get("openEnded") is True or metadata.get("maturity") or
            metadata.get("expiry") or metadata.get("maturityDate")):
        missing.append("maturity")
    if quote.get("marketOpen") is False:
        missing.append("market-closed")
    elif quote.get("marketOpen") is not True and not backup_pair:
        missing.append("market-status")
    # Once SG itself confirms termination, absent live prices, quote clocks,
    # gearing and market status are expected, not five separate repair faults.
    # The product remains permanently blocked, never promoted to analysis.
    if terminated or secondary_inactive:
        # No point escalating five dependent missing quote/clock/gearing fields
        # until the contradictory product status has been resolved. These
        # fields remain unavailable, not silently repaired or marked current.
        missing = [code for code in missing if code not in (
            "quote", "quote-time", "leverage", "leverage-time",
            "market-status", "market-closed")]
    if issuer_knockout:
        # Do not create fourteen false repair incidents for a product the
        # issuer explicitly confirms as knocked out. The original phone
        # observation stays historical, not a tradeable quote.
        missing = ["terminated"]
    # No independent DEGIRO feed exists: even a perfect issuer audit can NEVER
    # validate actual DEGIRO executable quotes/tradability.
    codes = list(dict.fromkeys(missing))
    observations = _observed_prices(quote, isin, now_ms) if verified else []
    cross_check = _market_cross_check(observations)
    return {
        "isin": isin if valid_isin(isin) else None,
        "direction": direction if direction in ("LONG", "SHORT") else None,
        "state": "terminated" if terminated else ("analysis-evidence-complete" if calculated_leverage and not issuer_leverage_at else "issuer-evidence-complete") if not codes else "incomplete",
        "missing": codes,
        "messages": [CODES[code] for code in codes],
        # Removing dependent missing codes must never make an old quote look current.
        "quoteSourceAt": (data_pair.get("bidAt") if not (terminated or secondary_inactive)
                          and (quote_ok or backup_pair)
                          and _recent(data_pair.get("bidAt"), now_ms, QUOTE_MAX_MS)
                          and _recent(data_pair.get("askAt"), now_ms, QUOTE_MAX_MS)
                          else None),
        "identityEvidence": ("source-matched" if identity_matches else "list-confirmed"
                             if product.get('isinConfirmed') or broker_identity_matches else "missing"),
        "dataQuoteSource": (data_pair.get('source') if (quote_ok or backup_pair)
                            and not (terminated or secondary_inactive) else None),
        "dataQuoteKind": (None if terminated or secondary_inactive else
                          "market-observation" if backup_pair else "issuer" if quote_ok else None),
        "executionNote": "Datenabgleich abgeschlossen; keine Bestätigung eines ausführbaren DEGIRO-Kurses",
        "leverageObservation": (shared_leverage if shared_leverage and shared_leverage["current"]
                                else calculated_leverage or shared_leverage),
        "leverageReference": historical_leverage if ("leverage" in codes or "leverage-time" in codes) else None,
        # Keep an absent standalone issuer clock distinct from an accepted
        # shared observation/calculation. Never copy that context into the
        # issuer's original timestamp field.
        "timeEvidence": {
            "missing": [code for code in codes if code in ('quote-time', 'leverage-time', 'ko-time')],
            "leverageBasis": ('unavailable' if terminated or secondary_inactive else
                'original-issuer-time' if _recent(issuer_leverage_at, now_ms, QUOTE_MAX_MS) else
                'shared-issuer-observation' if shared_leverage and shared_leverage['current'] else
                'calculated-input-times' if calculated_leverage else 'unconfirmed'),
            "terms": {key: _term_time_evidence(quote, key, now_ms)
                for key in ('ko', 'strike')
                if verified and isinstance(condition := (quote.get('conditions') or {}).get(key), dict)},
        },
        "leverageSourceAt": (issuer_leverage_at if not (terminated or secondary_inactive)
                              and "leverage-time" not in codes
                              and _recent(issuer_leverage_at, now_ms, QUOTE_MAX_MS)
                              else None),
        "issuerLeverageObservation": (dict(value=quote.get("leverage"), at=issuer_leverage_at,
                                           source=quote.get("source"))
                                      if _positive(quote.get("leverage"))
                                      and _recent(issuer_leverage_at, now_ms, QUOTE_MAX_MS)
                                      and quote.get("leverageEstimated") is not True else None),
        "source": str(quote.get("source") or "Emittenten- und Ersatzquellen")[:80],
        "sourceObservations": observations,
        "snapshotId": quote.get("snapshotId"),
        "sourceRecovery": quote.get("sourceRecovery", []),
        # Diagnostic-only, bounded provenance. Secondary inactive is a
        # conflict requiring issuer confirmation, NOT a new termination proof.
        "sourceStatusEvidence": {
            "issuerVerified": verified,
            "issuerStatus": status if type(status) is int else None,
            "issuerRawStatus": metadata.get("sgStatus") if type(metadata.get("sgStatus")) is int else None,
            "issuerTerminal": terminated,
            "terminalKind": "knocked_out" if issuer_knockout else None,
            "terminalDate": terminal_proof.get("confirmedOn") if issuer_knockout else None,
            "terminalSourceUrl": terminal_proof.get("sourceUrl") if issuer_knockout else None,
            "secondaryInactive": secondary_inactive,
            "secondarySource": fallback_fields.get("source") if secondary_inactive else None,
            "secondaryCheckedAt": fallback_fields.get("checkedAt") if secondary_inactive else None,
            "sgFailureCode": sg_failure_code,
            "issuerQuoteFailureProvider": failure_provider,
            "issuerQuoteFailureCode": failure_code,
            "sgLastFailureStage": sg_stage,
            "swissquoteState": (quote.get("swissquoteBackup") or {}).get("state"),
            "swissquoteReasonCode": str((quote.get("swissquoteBackup") or {}).get("reasonCode") or "")[:60] or None,
        },
        "oneSidedQuote": deepcopy(quote.get("oneSidedQuote")) if verified and not terminated else None,
        "nativeCurrency": native_currency,
        "thirdSourceEvidence": quote.get("swissquoteBackup"),
        "fieldRecovery": quote.get("comdirectFieldsBackup"),
        "marketCrossCheck": cross_check,
        "researchLinks": _research_links(isin),
        "issuerVenue": "Swiss DOTS (CHF)" if swiss_dots else None,
        "venueEvidence": "https://www.finanzen.ch/derivate/"+isin.lower() if swiss_dots else None,
        "brokerVenueEvidence": broker_venue if has_broker_venue else None,
        "brokerVenueStatus": dict(venue_status, required=False, researchGate=False,
                                  brokerDisplayObserved=bool(has_broker_venue),
                                  executionVerified=False),
        "venueAction": None,
        "autoRecovery": ("Vom Emittenten als beendet gemeldet · keine neue Handelsfreigabe; fehlende laufende Kurse sind kein Reparaturfehler"
                         if terminated else "SG stellt nur Geld; Briefkurs fehlt beim Anbieter. Quellen werden erneut geprüft, keine Handelsfreigabe."
                         if quote.get("quoteFailureCode") == "SG_BID_ONLY" else "Vorhandene Emittenten- und Ersatzquellen werden bei der nächsten Aktualisierung erneut geprüft"),
        "degiroVerified": False,
        "tradeApproved": False,
    }


def _retain_recent_issuer_leverage(item, quote, before, now_ms):
    """Keep a still-current original issuer proof across a transient fallback cycle."""
    if ("leverage-time" not in item.get("missing", []) or not isinstance(quote, dict)
            or quote.get("isin") != item.get("isin") or quote.get("productVerified") is not True
            or quote.get("leverageEstimated") is True):
        return
    prior = before.get("issuerLeverageObservation") if isinstance(before, dict) else None
    if (not isinstance(prior, dict) or not _positive(prior.get("value"))
            or not _recent(prior.get("at"), now_ms, QUOTE_MAX_MS)
            or not _positive(quote.get("leverage"))
            or not math.isclose(float(prior["value"]), float(quote["leverage"]), rel_tol=1e-9, abs_tol=1e-9)):
        return
    item["missing"] = [code for code in item["missing"] if code != "leverage-time"]
    item["messages"] = [CODES[code] for code in item["missing"]]
    item["leverageSourceAt"] = prior["at"]
    item["issuerLeverageObservation"] = dict(prior)
    item['timeEvidence']['leverageBasis'] = 'original-issuer-time'
    item['timeEvidence']['missing'] = [code for code in item['timeEvidence']['missing'] if code != 'leverage-time']
    if not item["missing"]:
        item["state"] = "issuer-evidence-complete"



def _retain_historical_leverage_reference(item, before, now_ms):
    """Keep a previously verified same-list reference, not the live leverage.

    The caller has already checked that previous belongs to the same list
    generation. A new list, issuer terminal status or expired original clock
    must never inherit this historical research observation.
    """
    if (item.get('state') in ('terminated', 'excluded-factor')
            or not any(key in item.get('missing', ()) for key in ('leverage', 'leverage-time'))
            or not valid_isin(item.get('isin')) or item.get('leverageReference')
            or not isinstance(before, dict) or before.get('isin') != item['isin']):
        return
    from leverage_backup import HISTORICAL_REFERENCE_MAX_AGE_SECONDS
    def acceptable(value):
        return (_positive(value.get('value')) and
                _recent(value.get('at'), now_ms, HISTORICAL_REFERENCE_MAX_AGE_SECONDS * 1000) and
                value.get('kind') in ('historical-issuer-leverage', 'historical-calculated-gearing') and
                value.get('researchOnly') is True and value.get('tradeApproved') is False and
                value.get('current') is False and bool(value.get('source')))
    prior = before.get('leverageReference') or {}
    if isinstance(prior, dict) and acceptable(prior):
        item['leverageReference'] = deepcopy(prior)
        return
    # Older audits predate the explicit historical field. Their own validated
    # issuer observation or time-aligned calculation may form the reference.
    status = before.get('sourceStatusEvidence') or {}
    if status.get('issuerVerified') is not True:
        return
    issuer = before.get('issuerLeverageObservation') or {}
    if (isinstance(issuer, dict) and _positive(issuer.get('value')) and
            _recent(issuer.get('at'), now_ms, HISTORICAL_REFERENCE_MAX_AGE_SECONDS * 1000)
            and issuer.get('source')):
        item['leverageReference'] = dict(value=issuer['value'], at=issuer['at'],
            source=str(issuer['source'])[:80], kind='historical-issuer-leverage',
            label='Letzter Originalhebel', current=False, researchOnly=True, tradeApproved=False,
            note='Frühere Emittenten-Originalzeit; nicht als aktueller Hebel oder Handelskurs nutzen.')
        return
    previous_observation = before.get('leverageObservation') or {}
    if (isinstance(previous_observation, dict) and previous_observation.get('kind') == 'calculated-gearing'
            and previous_observation.get('current') is True
            and (before.get('timeEvidence') or {}).get('leverageBasis') == 'calculated-input-times'
            and _positive(previous_observation.get('value'))
            and _recent(previous_observation.get('at'), now_ms, HISTORICAL_REFERENCE_MAX_AGE_SECONDS * 1000)):
        item['leverageReference'] = dict(value=previous_observation['value'],
            at=previous_observation['at'], source='Bob · früherer geprüfter Berechnungslauf',
            kind='historical-calculated-gearing', label='Historisch berechneter Hebel',
            current=False, researchOnly=True, tradeApproved=False,
            note='Früherer belegter Analysehebel; Quellenzeit bleibt historisch, Handelsfreigabe bleibt gesperrt.')

def _retain_verified_terminal(item, before, quote):
    """Carry only an exact, previously issuer-verified terminal status.

    The issuer may temporarily return no metadata after a restart. A prior
    explicit terminal SG status is not an expiring live quote, and must not
    turn into fifteen unrelated missing-price incidents. Provenance is retained;
    a new list generation or new verified issuer status does not inherit it.
    """
    if (not isinstance(before, dict) or before.get('state') != 'terminated'
            or before.get('isin') != item.get('isin')
            or item.get('state') == 'terminated'
            or not valid_isin(item.get('isin'))
            or isinstance(quote, dict) and quote.get('productVerified') is True):
        return
    previous = before.get('sourceStatusEvidence') or {}
    raw = previous.get('issuerRawStatus')
    if (previous.get('issuerVerified') is not True
            or previous.get('issuerTerminal') is not True
            or previous.get('issuerStatus') != 2
            or type(raw) is not int or not (raw & (2 | 8 | 16 | 32))
            or before.get('tradeApproved') is True):
        return
    if isinstance(quote, dict) and quote.get('isin') not in (None, item['isin']):
        return
    from copy import deepcopy
    item.update(state='terminated', missing=['terminated'],
                messages=[CODES['terminated'] +
                          ' · zuletzt mit Emittentenstatus bestätigt; neuer Abruf derzeit nicht verfügbar'],
                source=str(before.get('source') or 'Emittent')[:80],
                sourceStatusEvidence=dict(deepcopy(previous),
                    carriedForward=True, currentIssuerAvailable=False),
                quoteSourceAt=None, leverageSourceAt=None,
                dataQuoteSource=None, dataQuoteKind=None,
                leverageObservation=None, issuerLeverageObservation=None,
                timeEvidence=dict(missing=[], leverageBasis='unavailable', terms={}),
                sourceObservations=[], degiroVerified=False, tradeApproved=False,
                autoRecovery='Früheren verifizierten Endstatus beibehalten; erneute Emittentenprüfung ohne Handelsfreigabe')


def build(feed, quotes, now_ms=None, previous=None):
    now_ms = now_ms if now_ms is not None else datetime.now(timezone.utc).timestamp()*1000
    previous = previous if isinstance(previous, dict) else {}
    generation = feed.get("listUploadedAt") if isinstance(feed, dict) else None
    if not isinstance(feed, dict) or feed.get("listOrigin") != "degiro-screenshot" or not generation:
        return {"status": "waiting-for-screenshot", "lastCheckedAt": datetime.fromtimestamp(now_ms/1000,timezone.utc).isoformat(),
                "listUploadedAt": None, "total": 0, "incomplete": 0, "needsHelp": 0,
                "items": [], "readOnly": True, "degiroConnected": False}
    old = {x["isin"]: x for x in previous.get("items", []) if isinstance(x, dict) and x.get("isin")} if previous.get("listUploadedAt") == generation else {}
    items = []
    for product in feed.get("products", [])[:12]:
        if not isinstance(product, dict):
            continue
        isin = str(product.get("isin") or "").upper()
        quote = quotes.get(isin)
        item = examine(product, quote, now_ms, generation,
                       confirmed_list_factor=_confirmed_constant_leverage_label(product))
        # Optional broker-execution diagnostics. Never alters the issuer audit,
        # rank, paper selection or any real-order permission.
        from degiro_execution_research import (
            listing_venues, knockout_settlement, account_product_permissions,
        )
        issuer = quote if isinstance(quote, dict) else {}
        terms = issuer.get("metadata") if isinstance(issuer.get("metadata"), dict) else {}
        item["executionResearch"] = {
            "listing": listing_venues(feed.get("products"), isin, generation),
            "accountCategory": account_product_permissions(
                product_group=product.get("productType") or terms.get("type"),
                observation=product.get("accountProductPermission")),
            "knockoutSettlement": knockout_settlement(
                issuer_terminated=(item.get("state") == "terminated"
                    and (item.get("sourceStatusEvidence") or {}).get("issuerTerminal") is True),
                knockout_at=issuer.get("knockoutAt"),
                residual_amount=issuer.get("residualAmount"),
                residual_currency=issuer.get("residualCurrency"),
                cash_booking=product.get("cashBookingEvidence")),
            "stopExecution": "REQUIRES_OBSERVED_PRODUCT_TRIGGER_AND_BROKER_RULES",
            "orderRuleReview": "REQUIRES_BROKER_ORDER_FORM_EVIDENCE",
            "orderLifecycle": "REQUIRES_ORIGINAL_ORDER_ID_AND_EVENTS",
            "tradeApproved": False, "brokerOrderSubmitted": False,
        }
        before = old.get(isin, {})
        _retain_verified_terminal(item, before, quote)
        _retain_recent_issuer_leverage(item, quote, before, now_ms)
        _retain_historical_leverage_reference(item, before, now_ms)
        # Track each missing proof independently. A changing leverage clock
        # must not reset a persistent quote/identity fault and falsely close it.
        previous_counts = before.get("missingChecks")
        if not isinstance(previous_counts, dict):
            previous_counts = {code: int(before.get("consecutiveChecks", 0))
                               for code in before.get("missing", [])}
        counts = {code: min(99999, int(previous_counts.get(code, 0)) + 1)
                  for code in item["missing"] if item["state"] not in ('terminated', 'excluded-factor')}
        item["missingChecks"] = counts
        prior_since=before.get('missingSince') or {}
        stamp=datetime.fromtimestamp(now_ms/1000,timezone.utc).isoformat()
        item['missingSince']={code:prior_since.get(code) or stamp for code in counts}
        same = bool(set(before.get("missing", [])) & set(item["missing"]))
        item["consecutiveChecks"] = max(counts.values(), default=0)
        item["firstSeenAt"] = before.get("firstSeenAt") if same else datetime.fromtimestamp(now_ms/1000,timezone.utc).isoformat()
        item["needsKiHelp"] = item["consecutiveChecks"] >= 3 and bool(item["missing"])
        recovered = sorted(set(before.get('missing', [])) - set(item['missing']))
        if item['state'] == 'excluded-factor':
            # Exclusion is not recovery of the previously missing original data.
            item['lastRecoveredAt'] = None
            item['recoveredFields'] = []
        elif recovered and item['state'] != 'terminated':
            item['lastRecoveredAt'] = datetime.fromtimestamp(now_ms/1000, timezone.utc).isoformat()
            item['recoveredFields'] = recovered
        else:
            item['lastRecoveredAt'] = before.get('lastRecoveredAt')
            item['recoveredFields'] = before.get('recoveredFields', [])
        import product_repair_learning
        learning_before = before
        if not learning_before:
            prior = next((p for p in previous.get('items', []) if p.get('isin') == isin), {})
            remembered = prior.get('repairLearning') or {}
            learning_before = {'repairLearning': {k: remembered[k] for k in ('sourceSuccesses', 'history') if k in remembered}}
        item["repairLearning"] = product_repair_learning.update(item, learning_before, now_ms)
        items.append(item)
    checked = datetime.fromtimestamp(now_ms/1000,timezone.utc).isoformat()
    incomplete = sum(item["state"] == "incomplete" for item in items)
    market_closed_weekend = datetime.fromtimestamp(now_ms/1000, ZURICH).weekday() >= 5
    return {"status": "ok" if items else "waiting-for-screenshot", "lastCheckedAt": checked,
            "marketContext": ("DEGIRO-Wochenende · letzter datierter Handelswert bleibt historisch"
                              if market_closed_weekend else "Handelszeit und Quellzeit je Produkt getrennt prüfen"),
            "listUploadedAt": generation, "total": len(items), "incomplete": incomplete,
            "needsHelp": sum(item["needsKiHelp"] for item in items), "items": items,
            "terminated": sum(item["state"] == "terminated" for item in items),
            "excluded": sum(item["state"] == "excluded-factor" for item in items),
            "readOnly": True, "degiroConnected": False,
            "sourcePolicy": "issuer-and-existing-authorised-backups",
            "note": "Ausführbare DEGIRO-Kurse und Kontoverfügbarkeit sind nicht angeschlossen. Fehlende Nachweise sperren die Freigabe. Kein Echtgeldhandel."}


def init(conn):
    import broker_venue_evidence
    broker_venue_evidence.init(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_degiro_product_audit (
        id INTEGER PRIMARY KEY CHECK(id=1), payload JSONB NOT NULL,
        checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")


_PREVIOUS_NOT_READ = object()
_FEED_BINDING_KEY = '_ownerProductFeedBinding'
_FEED_BINDING_MAX_BYTES = 512 * 1024
_FEED_BINDING_MAX_NODES = 20_000


def _bounded_feed_source(feed):
    """Check memory bounds before an encoder can allocate a large string/key list."""
    nodes, string_bytes = _FEED_BINDING_MAX_NODES, _FEED_BINDING_MAX_BYTES

    def visit(value, depth=0):
        nonlocal nodes, string_bytes
        nodes -= 1
        if nodes < 0 or depth > 32:
            raise ValueError('Feed diagnostic complexity bound')
        if isinstance(value, (dict, list)):
            if len(value) > nodes:
                raise ValueError('Feed diagnostic item bound')
            if isinstance(value, dict):
                for key, child in value.items():
                    if not isinstance(key, str):
                        raise ValueError('Non-JSON feed key')
                    visit(key, depth + 1)
                    visit(child, depth + 1)
            else:
                for child in value:
                    visit(child, depth + 1)
        elif isinstance(value, str):
            if len(value) > string_bytes:
                raise ValueError('Feed diagnostic string bound')
            string_bytes -= 2
            # Measure JSON escaping/UTF-8 in small chunks before iterencode()
            # can build one string token. No unbounded full-feed copy is made.
            for offset in range(0, len(value), 4096):
                string_bytes -= len(json.dumps(value[offset:offset + 4096],
                    ensure_ascii=False).encode('utf-8')) - 2
                if string_bytes < 0:
                    raise ValueError('Feed diagnostic byte bound')
        elif value is not None and type(value) not in (bool, int, float):
            raise ValueError('Non-JSON feed value')
    visit(feed)


def valid_feed_binding(value):
    return isinstance(value, str) and re.fullmatch(r'sha256-v1:[0-9a-f]{64}', value) is not None


def feed_binding(feed):
    """Private identity of the exact original DB payload, before enrichment.

    Object-key order is irrelevant, array order and all original values are
    retained. No read/commit clock or freshly attached broker proof is added.
    A malformed source can never acquire a valid diagnostic binding.
    """
    if not isinstance(feed, dict):
        return None
    try:
        _bounded_feed_source(feed)
        encoder = json.JSONEncoder(sort_keys=True, separators=(',', ':'),
                                   ensure_ascii=False, allow_nan=False)
        digest = hashlib.sha256(b'bob-product-feed-v1\0')
        size = 0
        for chunk in encoder.iterencode(feed):
            raw = chunk.encode('utf-8')
            size += len(raw)
            if size > _FEED_BINDING_MAX_BYTES:
                return None
            digest.update(raw)
    except (TypeError, ValueError, OverflowError, RecursionError, UnicodeError):
        return None
    return 'sha256-v1:' + digest.hexdigest()


def storage_report(report):
    """Return the durable evidence, excluding values derived from read time.

    ``checked_at`` is the authoritative successful-run clock.  Persisting the
    same clock again inside the large JSONB value forced PostgreSQL to replace
    its TOAST value every cycle.  Observation ages are likewise reconstructed
    from their original bid/ask clocks when the report is read.
    """
    stored = deepcopy(report) if isinstance(report, dict) else {}
    stored.pop("lastCheckedAt", None)
    for item in stored.get("items", []):
        if not isinstance(item, dict):
            continue
        venue = item.get("brokerVenueStatus")
        if isinstance(venue, dict):
            venue.pop("checkedAt", None)
        for observation in item.get("sourceObservations", []):
            if isinstance(observation, dict):
                observation.pop("ageSeconds", None)
    return stored


def storage_identity(report):
    """Compare only values that can change audit decisions or provenance."""
    identity = storage_report(report)
    # Source binding is compared separately from unchanged audit semantics.
    identity.pop(_FEED_BINDING_KEY, None)
    for item in identity.get("items", []):
        if not isinstance(item, dict):
            continue
        counts = item.get("missingChecks")
        if isinstance(counts, dict):
            item["missingChecks"] = {
                code: min(3, value) if type(value) is int else value
                for code, value in counts.items()
            }
        if type(item.get("consecutiveChecks")) is int:
            item["consecutiveChecks"] = min(3, item["consecutiveChecks"])
        if not item.get("missing"):
            item.pop("firstSeenAt", None)
    return identity


def runtime_report(stored, checked_at=None, now_ms=None):
    """Rehydrate read-time fields without changing original evidence clocks."""
    report = deepcopy(stored) if isinstance(stored, dict) else {}
    report.pop(_FEED_BINDING_KEY, None)
    if isinstance(checked_at, datetime):
        checked = checked_at.astimezone(timezone.utc).isoformat()
    elif isinstance(checked_at, str):
        checked = checked_at
    else:
        checked = report.get("lastCheckedAt")
    if checked:
        report["lastCheckedAt"] = checked
    now_ms = (datetime.now(timezone.utc).timestamp()*1000
              if now_ms is None else now_ms)
    for item in report.get("items", []):
        if not isinstance(item, dict):
            continue
        venue = item.get("brokerVenueStatus")
        if isinstance(venue, dict) and checked:
            venue["checkedAt"] = checked
        for observation in item.get("sourceObservations", []):
            if not isinstance(observation, dict):
                continue
            bid_at, ask_at = (_time_ms(observation.get(key))
                              for key in ("bidAt", "askAt"))
            if bid_at is None or ask_at is None:
                continue
            observation["ageSeconds"] = round(
                max(now_ms-bid_at, now_ms-ask_at)/1000, 1)
            observation["current"] = (
                _recent(observation.get("bidAt"), now_ms, QUOTE_MAX_MS)
                and _recent(observation.get("askAt"), now_ms, QUOTE_MAX_MS))
    return report


def load(conn, now_ms=None, *, source_context=None):
    """Load one audit with the independent successful-run clock."""
    row = conn.execute(
        "SELECT payload,checked_at FROM bob_degiro_product_audit WHERE id=1"
    ).fetchone()
    if source_context is not None:
        raw = row[0] if row and isinstance(row[0], dict) else {}
        binding = raw.get(_FEED_BINDING_KEY)
        source_context['auditFeedBinding'] = (binding if valid_feed_binding(binding)
            else False if _FEED_BINDING_KEY in raw else None)
    if not row:
        return None
    checked_at = row[1] if len(row) > 1 else None
    return runtime_report(row[0], checked_at, now_ms)


def store(conn, feed, quotes, now_ms, *, previous=_PREVIOUS_NOT_READ,
          previous_source_context=None):
    import broker_venue_evidence
    # Hash only the already-read original payload, never attach()'s runtime
    # venue/history augmentation. The returned report remains unchanged.
    try:
        binding = feed_binding(feed)
    except Exception:
        binding = None  # Optional provenance cannot interrupt the original audit.
    feed = broker_venue_evidence.attach(conn, feed, datetime.fromtimestamp(now_ms/1000, timezone.utc))
    if previous is _PREVIOUS_NOT_READ:
        previous_source_context = {}
        previous = load(conn, now_ms, source_context=previous_source_context)
    report = build(feed, quotes, now_ms, previous)
    previous_binding = (previous_source_context or {}).get('auditFeedBinding')
    binding_changed = isinstance(previous, dict) and previous_binding != binding
    before = after = None
    if isinstance(previous, dict) and not binding_changed:
        before, after = storage_identity(previous), storage_identity(report)
    clock_only = before is not None and before == after
    if clock_only:
        # Preserve the existing external TOAST pointer.  The small heap row
        # still records that this exact evidence completed successfully.
        conn.execute("UPDATE bob_degiro_product_audit SET checked_at=NOW() WHERE id=1")
    else:
        durable = storage_report(report)
        if binding is not None:
            durable[_FEED_BINDING_KEY] = binding
        conn.execute("""INSERT INTO bob_degiro_product_audit(id,payload,checked_at)
            VALUES(1,%s::jsonb,NOW()) ON CONFLICT(id)
            DO UPDATE SET payload=EXCLUDED.payload, checked_at=EXCLUDED.checked_at""",
            (json.dumps(durable, ensure_ascii=False),))
    from audit_write_metrics import observe
    observe(clock_only, before, after, binding_changed=binding_changed)
    import product_repair_learning
    product_repair_learning.install(report)
    return report



def research_compatibility_view(stored, now_ms, listed_products=()):
    """View old audit rows under the current research rules, without re-dating.

    Source-backed bid/ask/KO timestamps, database records and the original audit
    completion timestamp are immutable. An older venue *research blocker* is
    removed from this read-only display only; this grants no broker execution.
    The official BNP factor retains its issuer identity proof. The second
    Constant Leverage screenshot type is projected only when the exact
    original same-generation DEGIRO list row is present. No quote clock,
    KO term or trade permission is invented.
    """
    if not isinstance(stored, dict) or not isinstance(stored.get("items"), list):
        return stored
    changed = False
    # Supplied only by read() after strict listUploadedAt generation equality.
    # An older list, a stale external title or an unmatched ISIN grants nothing.
    list_factors = {
        p["isin"]: p for p in listed_products
        if _confirmed_constant_leverage_label(p)
    }
    # The read() caller already verified this is the exact stored generation.
    # Require a full distinct ten-source universe before exposing original-list
    # membership that was actually proven by the parser's synced receipt. This
    # is *not* issuer identity, a quote, price clock, venue or trade permission.
    list_rows = listed_products if isinstance(listed_products, (list, tuple)) else ()
    list_ids = [p.get("isin") for p in list_rows if isinstance(p, dict)]
    original_list_identities = (
        set(list_ids) if len(list_rows) == 10 and len(list_ids) == 10
        and len(set(list_ids)) == 10
        and all(isinstance(i, str) and valid_isin(i) for i in list_ids)
        else set())
    output = []
    # An old weekend report may predate a later, immutable issuer KO proof.
    # This view is already bound by read() to the exact saved list generation.
    # Never alter the stored audit row, its completion time or quote clocks.
    from public_product_terms import TERMINAL, get_product
    by_list_isin = {p["isin"]: p for p in list_rows
                    if isinstance(p, dict) and isinstance(p.get("isin"), str)
                    and p["isin"] in original_list_identities}
    for raw in stored["items"]:
        if not isinstance(raw, dict):
            output.append(raw)
            continue
        isin = raw.get("isin")
        missing = raw.get("missing")
        event = TERMINAL.get(isin, {}) if isinstance(isin, str) else {}
        list_row = by_list_isin.get(isin) if isinstance(isin, str) else None
        previous_status = raw.get("sourceStatusEvidence") or {}
        exact_bnp_ko = (list_row is not None
            and raw.get("state") not in ("terminated", "excluded-factor")
            and raw.get("direction") == "LONG"
            and (list_row.get("productDirection") or list_row.get("direction")) == "LONG"
            and event.get("status") == "knocked_out"
            and event.get("source") == "BNP Paribas · offizielle Produktseite"
            and event.get("sourceUrl") ==
                "https://derivate.bnpparibas.com/product-details/" + isin + "/"
            and isinstance(event.get("confirmedOn"), str)
            # An exactly verified contradictory active issuer source is not
            # silently overridden by a historical research display.
            and not (isinstance(previous_status, dict)
                     and previous_status.get("issuerVerified") is True
                     and previous_status.get("issuerStatus") == 1))
        if exact_bnp_ko:
            # Static terminal records are never fetched over the network and
            # cannot become a live quote or a fresh source timestamp.
            confirmed = examine(list_row, get_product(isin), now_ms)
            if (confirmed.get("state") == "terminated"
                    and (confirmed.get("sourceStatusEvidence") or {}).get("terminalKind")
                        == "knocked_out"):
                confirmed["originalAuditState"] = raw.get("state")
                confirmed["originalAuditCheckedAt"] = stored.get("lastCheckedAt")
                confirmed["readOnlyTerminalProjection"] = True
                confirmed["needsKiHelp"] = False
                confirmed["missingChecks"] = {}
                confirmed["missingSince"] = {}
                confirmed["tradeApproved"] = False
                confirmed["degiroVerified"] = False
                output.append(confirmed)
                changed = True
                continue
        if (isin == "DE000PU0D101" or isin in list_factors) and raw.get("state") != "excluded-factor":
            # This is a type/exclusion projection, NOT a newly observed issuer
            # quote, original proof clock or evidence of account tradability.
            source_row = list_factors.get(isin) or {
                "isin":isin, "productDirection":raw.get("direction")}
            factor = examine(source_row, {}, now_ms,
                             confirmed_list_factor=isin in list_factors)
            factor["originalAuditState"] = raw.get("state")
            factor["originalAuditCheckedAt"] = stored.get("lastCheckedAt")
            factor["needsKiHelp"] = False
            output.append(factor)
            changed = True
            continue
        # The stored weekend projection may predate later manual-only link
        # additions. Restore just a user-opened URL for an exact identity on
        # the *same* verified 10-row list generation; do not re-date or
        # recalculate audit observations and do not invent issuer evidence.
        list_direction = ((list_row.get("productDirection") or list_row.get("direction"))
                          if list_row is not None else None)
        reference = (_research_links(isin)
                     if isinstance(isin, str) and raw.get("state") == "incomplete"
                     and raw.get("direction") in ("LONG", "SHORT")
                     and raw.get("direction") == list_direction else [])
        if reference and not raw.get("researchLinks"):
            raw = dict(raw, researchLinks=reference,
                       manualReferenceProjection=True)
            changed = True
        if not isinstance(missing, list):
            output.append(raw)
            continue
        removed = {"venue"} if "venue" in missing else set()
        if isin in original_list_identities and "list-identity" in missing:
            removed.add("list-identity")
        if not removed:
            output.append(raw)
            continue
        # Only the *list membership* diagnostic is repaired by the exact
        # ten-row source; every issuer/product term stays independently missing.
        row = deepcopy(raw)
        row["missing"] = [code for code in missing if code not in removed]
        if "list-identity" in removed and row.get("identityEvidence") in (None,"missing"):
            row["identityEvidence"] = "list-confirmed"
        if isinstance(row.get("messages"), list):
            if len(row["messages"]) == len(missing):
                row["messages"] = [message for code, message in
                                   zip(missing, row["messages"]) if code not in removed]
            else:
                row["messages"] = [CODES.get(code, "Nachweis prüfen")
                                   for code in row["missing"]]
        for key in ("missingChecks","missingSince"):
            if isinstance(row.get(key), dict):
                for code in removed: row[key].pop(code, None)
        counts = row.get("missingChecks")
        if isinstance(counts, dict):
            row["consecutiveChecks"] = max(
                [v for v in counts.values() if type(v) is int and v>=0],
                default=0)
            row["needsKiHelp"] = (row["consecutiveChecks"] >= 3 and
                                   bool(row["missing"]))
        if (row.get("state") == "incomplete" and not row["missing"] and
            isinstance(row.get("sourceStatusEvidence"), dict) and
            row["sourceStatusEvidence"].get("issuerVerified") is True):
            row["state"] = ("analysis-evidence-complete"
                            if row.get("leverageObservation") else
                            "issuer-evidence-complete")
        # Old report schema also stored a separate venue-action prompt and
        # brokerVenueStatus.required=true. The code-only research gate is gone,
        # so do not keep a contradictory screenshot request in the view.
        status = row.get("brokerVenueStatus")
        if isinstance(status, dict):
            row["brokerVenueStatus"] = dict(status,
                required=False, researchGate=False, executionVerified=False,
                brokerDisplayObserved=status.get("current") is True)
        row["venueAction"] = None
        row["researchVenueGateRequired"] = False
        row["tradeApproved"] = False
        row["degiroVerified"] = False
        output.append(row)
        changed = True
    if not changed:
        return stored
    view = dict(stored)
    view["items"] = output
    # These counters describe *the view* of saved research evidence. Do not
    # update lastCheckedAt, quoteSourceAt, leverageSourceAt or market status.
    if view.get("status") == "ok":
        view["incomplete"] = sum(x.get("state")=="incomplete" for x in output
                                  if isinstance(x,dict))
        view["needsHelp"] = sum(x.get("needsKiHelp") is True for x in output
                                 if isinstance(x,dict))
    view["excluded"] = sum(x.get("state")=="excluded-factor" for x in output
                           if isinstance(x,dict))
    view["terminated"] = sum(x.get("state")=="terminated" for x in output
                             if isinstance(x,dict))
    view["researchCompatibilityView"] = "venue-optional-and-list-membership-v3"
    view["underlyingAuditUnchanged"] = True
    return view


# Device-screen coverage and independent audit coverage describe different
# facts. In particular a visible minute is not an independently dated quote.
_HANDSET_SCREEN_FIELDS = {
    "currency": ("Währung",),
    "quote": ("Geld", "Brief", "Währung"),
    "leverage": ("Hebel",),
    "ko": ("KO-Schwelle",),
    "strike": ("Basispreis",),
    "ratio": ("Bv",),
}


def broker_display_quote(item, now_ms):
    """Separate DEGIRO display proof from independently dated issuer evidence.

    Only project an existing list-bound, validated handset observation. The
    displayed minute has no confirmed timezone, and capture/receipt clocks are
    not quote clocks. This object is never an input to the ranking or order gate.
    """
    if (item.get('state') in ('terminated', 'excluded-factor') or
            not isinstance(item.get('isin'), str) or not valid_isin(item['isin'])):
        return None
    observation = item.get('handsetObservation') or {}
    if (not isinstance(observation, dict) or observation.get('researchOnly') is not True or
            observation.get('historicalOnly') is not True or
            observation.get('tradeApproved') is not False or
            observation.get('executionConfirmed') is not False or
            observation.get('sourceTime') is not None or
            observation.get('code') not in ('COMPLETE', 'PARTIAL') or
            observation.get('quoteQuality')):
        return None
    fields = observation.get('fields') or {}
    if not isinstance(fields, dict):
        return None
    currency = fields.get('Währung')
    if currency not in ('EUR', 'CHF') or item.get('nativeCurrency') not in (None, '', currency):
        return None
    def number(value):
        return float(value.replace(',', '.')) if isinstance(value, str) and re.fullmatch(r'\d{1,9}(?:[,.]\d{1,4})?', value) else None
    bid, ask = number(fields.get('Geld')), number(fields.get('Brief'))
    if not (_positive(bid) and _positive(ask) and ask >= bid):
        return None
    displayed = fields.get('Anzeigezeit')
    if not isinstance(displayed, str) or not re.fullmatch(r'\d{2}/\d{2}/\d{4} \d{2}:\d{2}', displayed):
        return None
    try:
        datetime.strptime(displayed, '%d/%m/%Y %H:%M')
    except ValueError:
        return None
    observed, received = observation.get('observedAt'), observation.get('receivedAt')
    if not (_recent(observed, now_ms, 86_400_000) and _recent(received, now_ms, 86_400_000)):
        return None
    if _time_ms(observed) > _time_ms(received):
        return None
    venue = fields.get('Handelsplatz')
    if not isinstance(venue, str) or not re.fullmatch(r'[\w ./-]{2,48}', venue):
        return None
    evidence = item.get('brokerVenueEvidence') or {}
    expected = evidence.get('venue') if isinstance(evidence, dict) else None
    if isinstance(expected, str) and expected.casefold() != venue.casefold():
        return None
    return dict(isin=item['isin'], kind='degiro-display-observation',
                source='DEGIRO-App', bid=bid, ask=ask, currency=currency, venue=venue,
                displayedTime=displayed, displayTimePrecision='minute', displayTimezone=None,
                observedAt=observed, receivedAt=received, sourceTime=None,
                historicalOnly=True, researchOnly=True, current=False,
                executionConfirmed=False, tradeApproved=False, rankingsEligible=False)


def handset_reconciliation(item):
    """Project a targeted, read-only follow-up without promoting screen data."""
    observation = item.get("handsetObservation") or {}
    fields = observation.get("fields") or {}
    receipt = observation.get("latestReadReceipt") or {}
    missing = item.get("missing") or []
    visible = [code for code in missing
               if code in _HANDSET_SCREEN_FIELDS and
               all(fields.get(name) for name in _HANDSET_SCREEN_FIELDS[code])]
    # A known Future is an intentional scope exclusion, not an absent
    # product reading. Retain the original spot-audit codes unchanged.
    future_scope = "future" in missing
    scope_codes = [code for code in missing if future_scope and code in ("future", "underlying")]
    recovery = item.get("fieldRecovery") or {}
    observations = recovery.get("observations") or {} if isinstance(recovery, dict) else {}
    underlying = observations.get("underlying") or {} if isinstance(observations, dict) else {}
    underlying = underlying if isinstance(underlying, dict) else {}
    future_name = underlying.get("value") if (
        future_scope and underlying.get("conditionVerified") is True
        and isinstance(underlying.get("value"), str)
        and isinstance(recovery, dict) and recovery.get("isin") == item.get("isin")) else None
    # The source-time gates remain independent even if Anzeigezeit is present.
    complete = (receipt.get("code") == "COMPLETE" and
                receipt.get("hasObservation") is True and bool(fields))
    return dict(
        readerState="complete" if complete else
            "partial-or-failed" if observation else "not-observed",
        visibleButUnverified=visible,
        independentEvidenceMissing=list(missing),
        analysisScope="future-research-only" if future_scope else "spot-audit",
        scopeExclusions=scope_codes,
        openFieldEvidence=[code for code in missing if code not in scope_codes],
        observedUnderlying=future_name[:120] if future_name else None,
        displayedTimePresent=bool(fields.get("Anzeigezeit")),
        sourceTimeConfirmed=False,
        researchOnly=True, tradeApproved=False,
    )


def list_coverage(report):
    """Disjoint current-list outcomes; research coverage is not execution."""
    if report.get("status") != "ok":
        return None
    items = report.get("items")
    if not isinstance(items, list) or report.get("total") != len(items):
        return None
    if not all(isinstance(row, dict) and valid_isin(row.get("isin")) for row in items):
        return None
    if len({row["isin"] for row in items}) != len(items):
        return None
    counts = dict(total=len(items), factor=0, terminated=0, future=0,
                  swissDots=0, spotDataComplete=0, open=0,
                  futureOpenFields=0, swissDotsOpenFields=0,
                  researchOnly=True, tradeApproved=False)
    for item in items:
        state = item.get("state")
        missing = set(item.get("missing") or [])
        if state == "excluded-factor":
            counts["factor"] += 1
        elif state == "terminated":
            counts["terminated"] += 1
        elif "future" in missing:
            counts["future"] += 1
            counts["futureOpenFields"] += int(bool(missing - {"future", "underlying"}))
        elif (item.get("issuerVenue") == "Swiss DOTS (CHF)" or
              "Swiss DOTS" in str(item.get("dataQuoteSource") or "")):
            counts["swissDots"] += 1
            counts["swissDotsOpenFields"] += int(bool(missing))
        elif state in ("analysis-evidence-complete", "issuer-evidence-complete") and not missing:
            counts["spotDataComplete"] += 1
        else:
            counts["open"] += 1
    return counts


def read(conn, now_ms=None, *, source_context=None):
    now_ms = now_ms if now_ms is not None else datetime.now(timezone.utc).timestamp()*1000
    # Check against current list generation, not an old audit after a fresh upload.
    report = (load(conn, now_ms) if source_context is None else
              load(conn, now_ms, source_context=source_context))
    feed_query = ("SELECT payload FROM bob_paper_products WHERE id=1" if source_context is None else
                  "SELECT payload,synced_at FROM bob_paper_products WHERE id=1")
    feed = conn.execute(feed_query).fetchone()
    if source_context is not None:
        # Optional owner-loader context: existing source clocks only, with the
        # original feed-write clock in the same query. No full feed is retained.
        from owner_product_evidence import context_from_feed
        try:
            source_context.update(context_from_feed(feed[0] if feed else None,
                                                   feed[1] if feed and len(feed) > 1 else None))
        except Exception:
            # Only the optional metadata becomes invalid. Keep all existing
            # report, learning, original quote and compatibility behavior.
            source_context.update(listUploadedAt=False, listCorrectionAt=False,
                                  feedWrittenAt=False, feedBinding=None)
    if not feed or feed[0].get("listOrigin") != "degiro-screenshot":
        return build({}, {}, now_ms)
    generation = feed[0].get("listUploadedAt")
    if not report or report.get("listUploadedAt") != generation:
        return {"status": "checking-new-list", "total":len(feed[0].get("products") or []),
                "lastCheckedAt":None,"listUploadedAt":generation,
                "incomplete":None,"needsHelp":None, "items":[],
                "readOnly":True,"degiroConnected":False}
    report = research_compatibility_view(
        report, now_ms, listed_products=feed[0].get("products") or [])
    # Handset data is an independent, historical, non-trading display layer.
    # NEVER overwrite issuer quotes, audit missing-codes, or trade approval.
    try:
        import android_observations
        from copy import deepcopy
        seen = {p.get('isin') for p in feed[0].get('products', []) if isinstance(p, dict)}
        # PostgreSQL cancels the transaction when the optional read times out.
        # Roll it back to a savepoint before the price study reads the same session.
        with conn.transaction() if hasattr(conn, 'transaction') else nullcontext():
            handset = android_observations.research_summary(
                conn, generation, seen, datetime.fromtimestamp(now_ms/1000, timezone.utc))
        if handset:
            # The audit and the original device observation are independent.
            # A later issuer terminal status must not erase a historical, already
            # saved screen observation. However this layer can NEVER establish a
            # current market quote, execution venue, leverage time or approval.
            report['items'] = [
                dict(deepcopy(item), handsetObservation=dict(
                    deepcopy(handset[item['isin']]),
                    historicalOnly=True,
                    terminalAtAudit=item.get('state') == 'terminated',
                ))
                if item.get('isin') in handset and item.get('state') != 'excluded-factor'
                else item for item in report.get('items', [])
            ]
            report['handsetResearchOnly'] = True
            report['handsetReadCount'] = len(handset)
            # Read-only projection of the very same observations; no additional
            # DB or provider request, and no change to the independent audit.
            for item in report['items']:
                proof = broker_display_quote(item, now_ms)
                if proof is not None:
                    item['brokerDisplayQuote'] = proof
        # Count only current, non-excluded, non-terminal rows. Keep legacy
        # handsetReadCount intact for callers that use historical observations.
        eligible = [item for item in report.get('items', [])
                    if item.get('state') not in ('excluded-factor', 'terminated')]
        summaries = [handset_reconciliation(item) for item in eligible]
        report['items'] = [
            dict(item, handsetReconciliation=handset_reconciliation(item))
            if item.get('state') not in ('excluded-factor', 'terminated') else item
            for item in report.get('items', [])
        ]
        report['handsetReconciliation'] = dict(
            eligible=len(eligible),
            readerComplete=sum(s['readerState']=='complete' for s in summaries),
            readerPartialOrFailed=sum(s['readerState']=='partial-or-failed' for s in summaries),
            readerNotObserved=sum(s['readerState']=='not-observed' for s in summaries),
            independentComplete=sum(
                item.get('state') in ('analysis-evidence-complete', 'issuer-evidence-complete')
                and not item.get('missing') for item in eligible),
            independentOpen=sum(bool(s['independentEvidenceMissing']) for s in summaries),
            researchOnly=True, tradeApproved=False,
        )
    except Exception:
        # Missing read-only diagnostics may never block the genuine audit.
        report['handsetResearchUnavailable'] = True
    if not _recent(report.get("lastCheckedAt"), now_ms, REPORT_MAX_MS):
        report.update(status="stale", needsHelp=None, incomplete=None)
    else:
        import product_list_study
        report["priceStudy"] = product_list_study.summaries(conn, product_list_study.listed(feed[0]))
    report["listCoverage"] = list_coverage(report)
    return report


# Public health transports ONLY fixed diagnostics. Never include ISINs, product
# counts, prices, timestamps or the private screenshot list in a GitHub Issue.
PUBLIC_HELP_CODES = frozenset((
    "product-quote-evidence-missing",
    "product-leverage-clock-missing",
    "product-ko-validity-missing",
    "product-terms-evidence-missing",
))


def public_help_codes(report):
    """Strictly sanitized escalation for the independent GitHub watchdog.

    A stale check never proves that the underlying data problem disappeared.
    Closed markets alone, ended products, factors and mismatched futures are
    deliberate exclusions and not reparable missing-timestamp incidents.
    """
    if not isinstance(report, dict) or report.get("status") != "ok":
        return None  # No completed current audit: never certify recovery.
    codes = set()
    for item in report.get("items", [])[:12]:
        if not isinstance(item, dict) or item.get("needsKiHelp") is not True:
            continue
        missing = set(item.get("missing") or [])
        if missing & {"factor", "future", "terminated", "venue"}:
            continue
        if isinstance(item.get("missingChecks"), dict):
            missing = {code for code in missing if item["missingChecks"].get(code, 0) >= 3}
        if missing & {"quote", "quote-time"}:
            codes.add("product-quote-evidence-missing")
        if missing & {"leverage", "leverage-time"}:
            codes.add("product-leverage-clock-missing")
        if missing & {"ko", "ko-time"}:
            codes.add("product-ko-validity-missing")
        if missing & {"identity", "list-identity", "direction", "underlying", "currency", "strike", "ratio", "maturity"}:
            codes.add("product-terms-evidence-missing")
    return sorted(codes & PUBLIC_HELP_CODES)


