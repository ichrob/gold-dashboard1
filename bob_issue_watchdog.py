"""Independent, credentials-free service checks + GitHub issue escalation.

Invoked by scheduled GitHub Actions. Only fixed diagnostic codes and HTTP
availability are published to GitHub; no raw logs, headers, quote data, tokens,
trade IDs, names or provider error messages may enter the issue body.
"""
from datetime import datetime, timezone
import json
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote_plus
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

APP = "https://bob-private-scanner.onrender.com"
PUSH = "https://bob-push-service.onrender.com"
ISSUE_TITLE = "[Bob KI-Hilfe] Ungelöste Gesundheitsstörung"
CODES = {
    "repair-watch-stalled": "Reparaturüberwachung liefert keine neuen Prüfergebnisse",
    "cfd-worker-stopped": "CFD-Abrufdienst läuft nicht",
    "spot-change-worker-stopped": "Spot-Tagesänderungsdienst läuft nicht",
    "comparison-worker-stopped": "Quellenvergleich läuft nicht",
    "trade-setup-stalled": "Automatische Trade-Einrichtung benötigt technische Prüfung",
    "screenshot-import-failed": "Screenshot-Erkennung benötigt technische Prüfung",
    "scanner-unreachable": "Bob-Webdienst nicht erreichbar",
    "scanner-degraded": "Markt-/Hintergrunddaten werden als beeinträchtigt gemeldet",
    "market-worker-stopped": "Marktdatensammlung läuft nicht",
    "background-not-current": "Trade-/Fibonacci-Überwachung nicht aktuell",
    "research-worker-stopped": "Täglicher Forschungs-Worker läuft nicht",
    "push-unreachable": "Push-/Datenbankdienst nicht erreichbar",
    "push-unhealthy": "Push-/Datenbank-Gesundheitsprüfung fehlgeschlagen",
    "paper-unhealthy": "Papierkonten-Hintergrundstatus beeinträchtigt",
    "study-original-input-degraded": "Neue Originalkurs-Prüfungen für Studien wiederholt ungültig",
    "study-outcome-coverage-degraded": "Neue Originalstudien-Ausgänge wiederholt nicht auswertbar",
    "study-worker-stale": "Forschungsstudie wird während aktiver Sitzung nicht mehr geprüft",
    "product-quote-evidence-missing": "Emittentenkurse oder eigenständige Kurszeiten unvollständig",
    "product-leverage-clock-missing": "Emittentenhebel oder dessen eigener bzw. eindeutig gemeinsamer Zeitbezug fehlt",
    "product-ko-validity-missing": "KO-Wert oder dessen gültiger Datennachweis fehlt",
    "product-terms-evidence-missing": "Produktstammdaten oder zugehörige Nachweise unvollständig",
    # GitHub's own independent CI/health watchdogs. A successful /health
    # poll cannot close a failed build or a failed GitHub workflow.
    "ci-main-failed": "Produktiver GitHub-CI-Prüflauf fehlgeschlagen",
    "smoke-main-failed": "GitHub-Live-Smoke-Prüfung fehlgeschlagen",
    "collection-main-failed": "GitHub-Datensammlungsprüfung fehlgeschlagen",
    "watchdog-main-failed": "GitHub-KI-Fehlerwächterlauf fehlgeschlagen",
    "cloudflare-worker-error": "Cloudflare-Worker: belegte Laufzeitstörung",
    "cloudflare-observability-coverage": "Cloudflare-Protokollüberwachung unvollständig oder unbekannt",
}

# Internal marker to avoid closing unresolved incidents on an unavailable
# private audit. This marker is NOT an issue type and is never published.
PRODUCT_AUDIT_UNKNOWN = "_private-product-audit-unavailable"
PRODUCT_CODES = frozenset(code for code in CODES if code.startswith("product-"))
STUDY_CODES = frozenset(code for code in CODES if code.startswith("study-"))
# Cloudflare is NOT a GitHub workflow event. These faults need separate
# Cloudflare-side recovery evidence before any closure.
CLOUDFLARE_CODES = frozenset(code for code in CODES if code.startswith("cloudflare-"))
# These are verified by independent GitHub Actions evidence, not by a missing
# /health code. Only separately evidenced GitHub recovery may close them.
EXTERNAL_CODES = frozenset((
    "ci-main-failed", "smoke-main-failed",
    "collection-main-failed", "watchdog-main-failed",
))
# Worker incidents may recover only when both independent polls contain an
# explicit positive state for that same worker.  A missing projection is
# UNKNOWN, not evidence that a previously open incident has healed.
WORKER_CODES = frozenset((
    "cfd-worker-stopped", "spot-change-worker-stopped",
    "comparison-worker-stopped", "market-worker-stopped",
    "research-worker-stopped",
))
STUDY_SCOPE = "bob-original-study-watchdog-v1"
PRODUCT_CONFIRMATION_SECONDS = 120


class ProbeResult(list):
    """Diagnostic codes plus non-publishable positive recovery evidence."""

    def __init__(self, codes, *, worker_recovery=()):
        super().__init__(codes)
        self.worker_recovery = frozenset(
            code for code in worker_recovery if code in WORKER_CODES
        )


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def active_session(now=None):
    """Never interpret a market weekend pause as a failed trading worker."""
    local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Europe/Zurich"))
    return local.weekday() < 5 and 8 <= local.hour < 22


def decode(url, *, opener=urlopen):
    req = Request(url, headers={"Accept": "application/json", "User-Agent": "Bob-independent-watchdog/1"})
    with opener(req, timeout=30) as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError("body too large")
    doc = json.loads(raw)
    if not isinstance(doc, dict):
        raise ValueError("invalid document")
    return doc


def classify(app, background, push, *, market_open=True):
    """Never include raw, untrusted API strings or error details in the report."""
    errors = []
    if not isinstance(app, dict):
        errors.append("scanner-unreachable")
    else:
        if app.get("status") != "ok" and market_open:
            errors.append("scanner-degraded")
        supervision = app.get('repairSupervision') or {}
        if isinstance(supervision, dict) and supervision.get('state') in ('stopped','stalled'):
            errors.append('repair-watch-stalled')
        assistance = app.get("assistanceCodes")
        if isinstance(assistance, list):
            errors.extend(code for code in assistance if isinstance(code, str) and code in ("trade-setup-stalled", "screenshot-import-failed"))
        pending = app.get('repairPendingCodes') or []
        if isinstance(pending,list):
            errors.extend(code for code in pending if isinstance(code,str) and code in CODES)
        auxiliary = app.get('auxiliaryWorkers') or {}
        if isinstance(auxiliary,dict):
            for code in ('cfd-worker-stopped','spot-change-worker-stopped','comparison-worker-stopped'):
                state=auxiliary.get(code) or {}
                if isinstance(state,dict) and state.get('running') is False:
                    errors.append(code)
        collection = app.get("automaticCollection")
        if market_open and isinstance(collection, dict) and (
            collection.get("enabled") is not True or collection.get("running") is not True
        ):
            errors.append("market-worker-stopped")
        research = app.get("strategyResearch")
        if market_open and isinstance(research, dict) and research.get("enabled") is True and research.get("running") is not True:
            errors.append("research-worker-stopped")
    if market_open and (not isinstance(background, dict) or background.get("status") != "ok"):
        errors.append("background-not-current")
    if not isinstance(push, dict):
        errors.append("push-unreachable")
    elif push.get("ok") is not True:
        errors.append("push-unhealthy")
    else:
        if market_open and 8 <= datetime.now(ZoneInfo("Europe/Zurich")).hour < 22:
            paper = push.get("paperObservation")
            if isinstance(paper, dict):
                owner_paused = paper.get("state") == "paused" and paper.get("pauseReason") == "owner-storage-pause"
                if not owner_paused and paper.get("state") not in ("ok", "warming"):
                    errors.append("paper-unhealthy")
        if market_open:
            # Fixed public-safe research signals only. Absence/unavailability
            # is UNKNOWN: never interpret missing data as a verified recovery.
            research = push.get("studyHealth")
            if (isinstance(research,dict)
                    and research.get("scope")==STUDY_SCOPE
                    and research.get("readOnly") is True
                    and research.get("realOrders") is False
                    and research.get("status") in ("observed","stale")
                    and isinstance(research.get("codes"),list)
                    and len(research["codes"])<=len(STUDY_CODES)
                    and all(type(code) is str and code in STUDY_CODES
                            for code in research["codes"])
                    and len(research["codes"])==len(set(research["codes"]))):
                # Reject the entire projection when any code is unknown.
                # A mixed, forged list may not slip a "good" code through.
                errors.extend(research["codes"])
        if "productAuditCodes" in push:
            product_codes = push["productAuditCodes"]
            if not isinstance(product_codes, list):
                errors.append(PRODUCT_AUDIT_UNKNOWN)
            else:
                # Accept ONLY fixed diagnostic identifiers; never publish
                # arbitrary source errors, raw data or per-product values.
                # Live issuer quotes are expected only during the configured
                # trading window.  Static leverage, KO and terms evidence must
                # remain visible outside that window, but a pre-market quote
                # gap must not open a public repair incident that heals as soon
                # as the regular 08:00 source cycle starts.
                errors.extend(
                    code for code in product_codes
                    if (isinstance(code, str) and code in PRODUCT_CODES
                        and (market_open or code != "product-quote-evidence-missing"))
                )
        else:
            errors.append(PRODUCT_AUDIT_UNKNOWN)
    return sorted(set(errors))


def worker_recovery_evidence(app, *, market_open=True):
    """Return workers explicitly enabled *and* running in this observation.

    This evidence is kept inside the workflow and is never published.  An
    absent worker object, an intentional pause, or a partial object must not
    close an existing incident.
    """
    if not market_open or not isinstance(app, dict):
        return frozenset()
    recovered = set()
    auxiliary = app.get("auxiliaryWorkers")
    if isinstance(auxiliary, dict):
        for code in (
            "cfd-worker-stopped", "spot-change-worker-stopped",
            "comparison-worker-stopped",
        ):
            state = auxiliary.get(code)
            if (isinstance(state, dict)
                    and state.get("enabled") is True
                    and state.get("running") is True):
                recovered.add(code)
    collection = app.get("automaticCollection")
    if (isinstance(collection, dict)
            and collection.get("enabled") is True
            and collection.get("running") is True):
        recovered.add("market-worker-stopped")
    research = app.get("strategyResearch")
    if (isinstance(research, dict)
            and research.get("enabled") is True
            and research.get("running") is True):
        recovered.add("research-worker-stopped")
    return frozenset(recovered)


def probe(*, opener=urlopen, now=None):
    if not active_session(now):
        # A real outage remains relevant on weekends; avoid stale market-data
        # alerts while deliberately paused. Health endpoints are still tested.
        market_open = False
    else:
        market_open = True
    results = []
    for url in (APP + "/health", APP + "/health/background", PUSH + "/health"):
        try:
            results.append(decode(url, opener=opener))
        except (HTTPError, URLError, OSError, TimeoutError, ValueError, json.JSONDecodeError):
            results.append(None)
    return ProbeResult(
        classify(*results, market_open=market_open),
        worker_recovery=worker_recovery_evidence(
            results[0], market_open=market_open
        ),
    )


def issue_body(codes, at):
    # The free public GitHub repository requires aggressively redacted reports.
    selected = sorted(set(code for code in codes if code in CODES))
    lines = "\n".join("- " + c + ": " + CODES[c] for c in selected)
    return (
        "## KI-Hilfe für Bob angefordert\n\n"
        "**Erkannt (UTC):** " + at + "\n\n"
        "**Unbestätigte / ungelöste Fehler:**\n" + lines + "\n\n"
        "**Was Bob bereits versucht hat:** Die externen Gesundheitsprüfungen "
        "beobachten bekannte Worker und melden nur wiederholt bestätigte Abweichungen. "
        "Wiederherstellungen laufen ausschließlich über vorhandene, separat autorisierte "
        "Reparaturpfade und benötigen eine unabhängige Quittung. Die Prüfung wurde nach "
        "einer Wartefrist wiederholt und meldet weiter einen Fehler.\n\n"
        "**Arbeitsauftrag an die KI:** Den betroffenen Dienst sowie GitHub-Actions- und "
        "Render-Logs auf Ursachen prüfen. Fix mit Regressionstests implementieren und "
        "prüfen, bevor der produktive Code geändert wird. Keine Trades ausführen, keine "
        "Strategie-/Risikoregeln eigenmächtig ändern.\n\n"
        "Diese Meldung enthält bewusst keine Secrets, persönlichen Daten, Rohlogs oder "
        "Produkt-/Handelsinformationen. Diese GitHub-Issue ist in einem öffentlichen Repository sichtbar."
    )


def github_request(method, api_path, *, token, repo, data=None, opener=urlopen):
    if api_path.startswith("/search/"):
        url = "https://api.github.com" + api_path
    else:
        url = "https://api.github.com/repos/" + repo + api_path
    encoded = json.dumps(data).encode("utf-8") if data is not None else None
    request = Request(url, data=encoded, method=method, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": "Bearer " + token,
        "User-Agent": "Bob-independent-watchdog/1",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
    })
    with opener(request, timeout=25) as response:
        raw = response.read(200001)
    if len(raw) > 200000:
        raise ValueError("GitHub response too large")
    return json.loads(raw) if raw else {}


def issue_title(code):
    """Stable, allowlisted issue identity: one open issue per fault category."""
    if code not in CODES:
        raise ValueError("Unbekannter Fehlercode")
    return "[Bob KI-Hilfe] " + code


def _bounded_issue_pages(requester, *, token, repo, path_builder, search=False):
    """Bounded, lossless pagination, retrying from page ONE on oversized JSON.

    GitHub issue bodies may be very long. Fetching 100 public issues in one
    response exceeds the watchdog's existing 200 kB cap. Never lift that cap,
    silently drop an older canonical incident, or mistake a partial list for
    the full issue inventory.
    """
    MAX_ROWS = 250
    for size in (10, 5, 2, 1):
        collected = []
        try:
            for page in range(1, (MAX_ROWS // size) + 1):
                response = requester("GET", path_builder(size, page),
                                     token=token, repo=repo)
                if search and isinstance(response, dict):
                    if response.get("incomplete_results") is True:
                        raise ValueError("Issue-Suche unvollständig")
                    count = response.get("total_count")
                    if type(count) is int and count > MAX_ROWS:
                        raise ValueError("Issue-Suche zu umfangreich")
                    rows = response.get("items")
                else:
                    count = None
                    rows = response
                if not isinstance(rows, list) or len(rows) > size:
                    raise ValueError("Issue-Liste ungültig")
                collected.extend(rows)
                if len(rows) < size:
                    if search and type(count) is int and len(collected) < count:
                        # Search advertised more cases than it returned. Never
                        # create a new incident from a partial cross-check.
                        raise ValueError("Issue-Suche unvollständig")
                    return collected
                if type(count) is int and len(collected) >= count:
                    return collected
            raise ValueError("Issue-Liste unvollständig")
        except ValueError as exc:
            if str(exc) == "GitHub response too large":
                # Restart at page 1 with a smaller fixed page size. Moving
                # from page N of one size to page N of another skips issues.
                continue
            raise
    raise ValueError("GitHub response too large")


def open_issue_rows(*, token, repo, requester=github_request):
    """One complete indexed issue list plus independent GitHub title search.

    The independent search catches open help issues omitted from the list by
    transient GitHub API indexing. No creation when either source is partial.
    """
    issues = _bounded_issue_pages(
        requester, token=token, repo=repo,
        path_builder=lambda size,page: (
            "/issues?state=open&per_page=" + str(size) + "&page=" + str(page)))
    query = quote_plus(
        'repo:' + repo + ' is:issue is:open in:title "[Bob KI-Hilfe]"'
    )
    issues += _bounded_issue_pages(
        requester, token=token, repo=repo, search=True,
        path_builder=lambda size,page: (
            "/search/issues?q=" + query + "&per_page=" + str(size)
            + "&page=" + str(page)))
    unique = {}
    for row in issues:
        if isinstance(row, dict) and type(row.get("number")) is int:
            unique[row["number"]] = row
    return list(unique.values())


def open_issue_index(*, token, repo, requester=github_request):
    """Return canonical open help issues plus any later duplicates.

    GitHub's issues endpoint also contains pull requests and is paginated.  A
    bounded full scan prevents an older help issue from falling off the first
    page.  The oldest issue number is the stable canonical incident.
    """
    issues = open_issue_rows(token=token, repo=repo, requester=requester)

    allowed_titles = {ISSUE_TITLE} | {issue_title(code) for code in CODES}
    grouped = {}
    for row in issues:
        if (not isinstance(row, dict) or "pull_request" in row
                or not isinstance(row.get("number"), int)
                or row.get("title") not in allowed_titles):
            continue
        grouped.setdefault(row["title"], []).append(row["number"])

    indexed = {title: min(numbers) for title, numbers in grouped.items()}
    duplicates = [
        (title, number, indexed[title])
        for title, numbers in grouped.items()
        for number in sorted(set(numbers))
        if number != indexed[title]
    ]
    return indexed, duplicates


def sync_issue(codes, *, token, repo, at=None, requester=github_request,
               recovery_codes=None, verified_resolutions=None):
    """Keep individual open GitHub problems in sync with confirmed health faults.

    The public issue list is only an incident index, not a source of raw logs.
    Only infrastructure faults automatically close after verified recovery.
    Product proof incidents require original-source confirmation and explicit
    review. Missing diagnostic codes are not evidence of recovery.
    """
    if not token or repo != "ichrob/gold-dashboard1":
        raise ValueError("GitHub-Umgebung nicht freigegeben")
    at = at or utc_now()
    indexed, duplicates = open_issue_index(
        token=token, repo=repo, requester=requester
    )
    detected = sorted(set(code for code in codes if code in CODES))
    # When provided by main(), recovery_codes contains ONLY faults absent in
    # both separate polls. Never close an issue on a single absent reading.
    if recovery_codes is not None:
        recovery_codes = frozenset(code for code in recovery_codes if code in CODES)
    # This public watchdog sees only anonymous error codes. It cannot verify
    # the underlying broker or issuer records, so never auto-close product issues.
    # Data-dependent research findings need prospective ORIGINAL evidence
    # before closure. An empty/stale/missing health projection cannot close them.
    product_titles = {issue_title(code) for code in
                      PRODUCT_CODES | STUDY_CODES | EXTERNAL_CODES | CLOUDFLARE_CODES
                      | {"trade-setup-stalled", "screenshot-import-failed"}}
    actions = []

    def close_duplicates(rows):
        for _title, number, canonical in rows:
            # Close first. If the later comment fails, the next run will not
            # append another status marker to an already documented duplicate.
            requester("PATCH", "/issues/" + str(number), token=token,
                      repo=repo, data={"state": "closed", "state_reason": "duplicate"})
            requester("POST", "/issues/" + str(number) + "/comments",
                      token=token, repo=repo, data={
                          "body": (
                              "Doppelter Waechtervorgang; der bestehende Hauptvorgang #"
                              + str(canonical) + " bleibt offen. Stand: " + at
                              + " UTC.\n\n<!-- BOB_KI_STATUS:duplicate -->"
                          )
                      })
            actions.append("closed-duplicate-" + str(number))

    close_duplicates(duplicates)

    # GitHub's list view can briefly omit an issue during concurrent updates.
    # Re-read once before creating anything so a transient partial snapshot
    # cannot produce another help request with the same stable title.
    missing_titles = {
        issue_title(code) for code in detected if issue_title(code) not in indexed
    }
    if missing_titles:
        refreshed, refreshed_duplicates = open_issue_index(
            token=token, repo=repo, requester=requester
        )
        for title, number in refreshed.items():
            indexed[title] = min(indexed.get(title, number), number)
        already_closed = {number for _title, number, _canonical in duplicates}
        close_duplicates([
            row for row in refreshed_duplicates if row[1] not in already_closed
        ])

    # First create any missing problem; each fault maps to precisely one open
    # help request. No copies of private runtime logs are ever published.
    for code in detected:
        title = issue_title(code)
        if title in indexed:
            continue
        result = requester("POST", "/issues", token=token, repo=repo,
                           data={"title": title, "body": issue_body([code], at)})
        actions.append("opened-" + str(result.get("number", "?")))

    # Keep incidents open while failing, even if the user opened/read them.
    # Close only those problem categories that are now independently healthy.
    for title, number in indexed.items():
        if title != ISSUE_TITLE and title in {issue_title(code) for code in detected}:
            continue
        if title in product_titles:
            # A disappearing error code (or unavailable audit) cannot prove
            # source validity. Closure requires separately confirmed evidence.
            continue
        if title != ISSUE_TITLE:
            code = title.removeprefix("[Bob KI-Hilfe] ")
            if recovery_codes is not None and code not in recovery_codes:
                continue
        if title == ISSUE_TITLE and not detected:
            # Compatibility with old combined issue title.
            message = "Neue Einzelprobleme oder normalisierte Dienste; historischer Sammelbericht geschlossen."
        elif title == ISSUE_TITLE:
            message = "Durch einzeln gezählte KI-Hilfeanfragen ersetzt. Diese Sammelmeldung bleibt archiviert."
        else:
            message = "Unabhängige Nachprüfung: Diese Fehlerart ist nicht mehr aktiv."
        requester("POST", "/issues/" + str(number) + "/comments", token=token, repo=repo,
                  data={"body": message + " Stand: " + at + " UTC."})
        requester("PATCH", "/issues/" + str(number), token=token, repo=repo,
                  data={"state": "closed"})
        actions.append("closed-" + str(number))
        if title != ISSUE_TITLE and verified_resolutions is not None and recovery_codes is not None:
            verified_resolutions.append({
                "number": number, "code": title.removeprefix("[Bob KI-Hilfe] "),
                "verifiedAt": at, "proof": "two-clean-watchdog-polls"
            })
    if actions:
        return ",".join(actions)
    if PRODUCT_AUDIT_UNKNOWN in codes:
        return "audit-unavailable"
    return "already-open" if detected or any(t in product_titles for t in indexed) else "healthy"


def main():
    # Two consecutive independent polls prevent a single slow request or cold
    # start from generating an incident. /health performs only safe worker restarts.
    first = probe()
    # Both polls are mandatory for a *recovery* result. Previously an empty
    # first poll skipped the second poll and could close an issue without any
    # independent confirmation.
    time.sleep(15)
    second = probe()

    # A new public incident requires the same fault in both base polls. A
    # second-only failure is a new observation for the next run, not proof of
    # a persistent episode.
    confirmed_polls = [set(first), set(second)]
    detected_set = confirmed_polls[0] & confirmed_polls[1]

    # Product sources can need more than the workflow's fixed rollout wait to
    # repopulate after a zero-downtime deploy. Recheck only persistent product
    # findings after a longer settling interval before opening a public issue.
    persistent_product_codes = detected_set & PRODUCT_CODES
    if persistent_product_codes:
        time.sleep(PRODUCT_CONFIRMATION_SECONDS)
        third = set(probe())
        confirmed_polls.append(third)
        detected_set -= PRODUCT_CODES
        detected_set |= persistent_product_codes & third

    detected = sorted(detected_set)
    non_worker_recovery = (
        frozenset(CODES) - WORKER_CODES - set().union(*confirmed_polls)
    )
    worker_evidence = [
        getattr(first, "worker_recovery", frozenset()),
        getattr(second, "worker_recovery", frozenset()),
    ]
    # A positive enabled/running projection is not sufficient when any poll
    # still carries the same worker's pending fault code.  Fail closed across
    # every observation made by this run, including the optional third product
    # confirmation poll, so contradictory telemetry cannot close an incident.
    observed_worker_faults = set().union(*confirmed_polls) & WORKER_CODES
    healthy_workers = set.intersection(
        *(set(evidence) for evidence in worker_evidence)
    ) - observed_worker_faults
    healthy_twice = non_worker_recovery | healthy_workers
    at = utc_now()
    print("BOB_WATCHDOG at=" + at + " codes=" + ",".join(detected or ["healthy"]), flush=True)
    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not token or not repo:
        print("No GitHub issue token; local diagnostic mode only", flush=True)
        return 1 if any(code in CODES for code in detected) else 0
    verified_resolutions = []
    result = sync_issue(detected, token=token, repo=repo, at=at,
                        recovery_codes=healthy_twice,
                        verified_resolutions=verified_resolutions)
    print("BOB_WATCHDOG issue=" + result, flush=True)
    try:
        import bob_problem_mirror
        count=bob_problem_mirror.publish(token=token,repo=repo,
                                         verified_resolutions=verified_resolutions)
        print('BOB_WATCHDOG problem_snapshot=published count='+str(count),flush=True)
    except Exception as exc:
        print('BOB_WATCHDOG problem_snapshot=unavailable error='+type(exc).__name__,flush=True)
    # A successfully synchronized finding is a successful watchdog execution.
    # The open issue carries the unhealthy state; failing every scheduled run
    # would make workflow supervision unable to distinguish that state from a
    # broken probe or publication path.
    return 0


if __name__ == "__main__":
    sys.exit(main())
