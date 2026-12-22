"""Turn allowlisted Bob watchdog incidents into idempotent, public-safe AI handoffs.

Runs inside existing watchdog job, not a second paid service or LLM.
No model invocation, code execution, position change, or auto-merge.
"""
import os
import sys

from bob_issue_watchdog import CODES, issue_title, github_request, open_issue_rows

REPO = "ichrob/gold-dashboard1"
MARKER = "<!-- BOB_AI_HANDOFF_V1:"
MAX_PER_RUN = 3
MAX_COMMENT_ROWS = 250
COMMENT_PAGE_SIZES = (20, 10, 5, 2, 1)
TRUSTED_COMMENT_AUTHORS = frozenset(("ichrob", "github-actions[bot]"))
# Diagnostic code only; never emit arbitrary issue text, logs or data.
HINTS = {
    "repair-watch-stalled": ("repair_supervision.py", "test_bob_self_healing.py"),
    "cfd-worker-stopped": ("auxiliary_workers.py", "test_auxiliary_repair.py"),
    "spot-change-worker-stopped": ("auxiliary_workers.py", "test_spot_daily_change.py"),
    "comparison-worker-stopped": ("auxiliary_workers.py", "test_comparison_health.py"),
    "trade-setup-stalled": ("trade_auto_monitor.py", "test_trade_workflow.py"),
    "screenshot-import-failed": ("handset_ocr_engine.py", "test_handset_ocr_engine.py"),
    "scanner-unreachable": ("server.py", "test_startup_health.py"),
    "scanner-degraded": ("runtime_watchdog.py", "test_runtime_watchdog.py"),
    "market-worker-stopped": ("auto_collection.py", "test_auto_collection.py"),
    "background-not-current": ("background_push.py", "test_background_health.py"),
    "research-worker-stopped": ("strategy_lab_background.py", "test_strategy_lab_daily.py"),
    "push-unreachable": ("push_server.py", "test_push_monitor.py"),
    "push-unhealthy": ("push_server.py", "test_push_delivery_evidence.py"),
    "paper-unhealthy": ("paper_health.py", "test_paper_health.py"),
    "study-original-input-degraded": ("research_restart.py", "test_bob_study_health.py"),
    "study-outcome-coverage-degraded": ("research_restart.py", "test_research_restart.py"),
    "study-worker-stale": ("paper_simulation.py", "test_bob_study_health.py"),
    "product-quote-evidence-missing": ("product_quotes.py", "test_product_quotes.py"),
    "product-leverage-clock-missing": ("product_data_quality.py", "test_product_data_quality.py"),
    "product-ko-validity-missing": ("product_data_quality.py", "test_product_data_quality.py"),
    "product-terms-evidence-missing": ("public_product_terms.py", "test_public_product_terms.py"),
    # Independent GitHub Action signals, no private logs or CI output.
    "ci-main-failed": (".github/workflows/ci.yml", "test_bob_self_healing.py"),
    "smoke-main-failed": (".github/workflows/bob-live-smoke.yml", "test_startup_health.py"),
    "collection-main-failed": (".github/workflows/bob-collection-health.yml", "test_auto_collection.py"),
    "watchdog-main-failed": (".github/workflows/bob-self-healing.yml", "test_bob_self_healing.py"),
    # Separate Cloudflare read-only evidence, never inferred from GitHub CI.
    "cloudflare-worker-error": ("bob_cloudflare_observability.py", "test_cloudflare_incident_routing.py"),
    "cloudflare-observability-coverage": ("bob_cloudflare_observability.py", "test_bob_cloudflare_observability.py"),
}


def verified_cases(rows):
    """Only canonical known open health issues; never arbitrary public prose."""
    if not isinstance(rows, list):
        raise ValueError("invalid-issue-list")
    cases = {}
    titles = {issue_title(code): code for code in CODES}
    for row in rows:
        if not isinstance(row, dict) or row.get("state") != "open" or "pull_request" in row:
            continue
        code = titles.get(row.get("title"))
        number = row.get("number")
        author = row.get("user")
        if (code not in HINTS or type(number) is not int
                or not 1 <= number <= 99999999 or not isinstance(author, dict)
                or author.get("login") not in ("ichrob", "github-actions[bot]")):
            continue
        if code not in cases or number < cases[code]:
            cases[code] = number
    return sorted(((n, code) for code, n in cases.items()), key=lambda v: v[0])


def handoff(code, number):
    if code not in CODES or code not in HINTS or type(number) is not int:
        raise ValueError("invalid-case")
    source, test = HINTS[code]
    return (
        MARKER + code + " -->\n"
        "### Bob · KI-Reparaturübergabe (automatisch, nur öffentliche Fehlercodes)\n\n"
        "**Fall:** BOB-" + str(number) + "-" + code + "\n"
        "**Fehlerart:** " + CODES[code] + "\n"
        "**PR-Kennzeichnung:** Bei einem tatsächlichen Reparatur-PR die "
        "obige Fall-ID **genau einmal** in dessen Beschreibung angeben. "
        "Die Fall-ID verknüpft Reparatur und Originalnachweis; eine freigeschaltete "
        "Gemini-PR-Gegenprüfung darf auch andere sichere öffentliche PRs prüfen. "
        "Ein ausdrückliches Besitzer-Veto verhindert eine neue Gegenprüfung. "
        "Ohne echten PR kein Review.\n"
        "**Erster Code-Prüfpunkt:** " + source + "; möglicher Test: " + test + ".\n\n"
        "**Verantwortung:** Genau EINE KI ist pro Fehlerfall Code-Reparatur-Owner "
        "(ChatGPT oder separat autorisiertes Gemini); die andere darf "
        "standardmäßig unabhängig prüfen, sofern der Besitzer dies nicht "
        "ausdrücklich untersagt. Kein paralleler Fix desselben Falls, kein "
        "automatischer Merge. Ein GitHub-Issue "
        "startet selbst kein fremdes ChatGPT-Gespräch.\n"
        "**Übernahme und Abschluss:** Der zuständige Reparatur-Owner bestätigt "
        "die Übernahme im bestehenden Issue gemäß BOB_REPAIR_FLOW.md mit "
        "Originalzeit, nächster Prüfung und einer einzigen BOB_REPAIR_FLOW_V1-Zeile. "
        "Die Übergabe allein zählt nicht als Annahme. Tests, ausgelieferter Build "
        "und ursprüngliche Funktion getrennt nachweisen; administrative "
        "Abschlüsse zählen nicht als Reparaturerfolg.\n"
        "**ChatGPT-Reparaturwächter:** Originalursache anhand aktueller, berechtigter "
        "Diagnosen nachweisen; minimale Änderung als Pull Request mit Regressionstest "
        "vorschlagen. Kein PR oder Code-Fix ist hiermit bereits gestartet.\n\n"
        "**Gegenseitige Kontrolle:** Nach bereitgestelltem PR grundsätzlich "
        "unabhängig prüfen lassen, außer der Besitzer untersagt diese Prüfung "
        "ausdrücklich. Modellaufrufe nur mit separat verifizierten kostenlosen "
        "Anbieterrechten. **Status bis zum echten Review-Beleg: "
        "nicht überprüft.** Ohne diese Voraussetzung kein KI-Aufruf.\n\n"
        "**Qualitätsschranke:** CI erfolgreich, unabhängige Prüfung, anschließend "
        "separater Live-Nachweis. Nicht automatisch als gelöst markieren. "
        "Originale, KO-/Produktnachweise und Handels- oder Risikoregeln "
        "nie aus einer KI-Antwort ableiten. Keine Orders.\n"
    )


def trusted_handoff_exists(*, number, code, token, repo, requester):
    """Read a complete bounded comment history without oversized responses.

    A single ``per_page=100`` response can exceed github_request's deliberate
    200 kB cap when an established incident contains long evidence comments.
    Restart at page one with a smaller page size after that exact bounded-read
    failure.  Finding a trusted marker is conclusive; absence is conclusive
    only after reaching the end of the history.  Never publish a duplicate
    from a partial list.
    """
    marker = MARKER + code + " -->"
    for size in COMMENT_PAGE_SIZES:
        try:
            seen = 0
            for page in range(1, (MAX_COMMENT_ROWS // size) + 2):
                comments = requester(
                    "GET",
                    (f"/issues/{number}/comments?per_page={size}"
                     f"&page={page}"),
                    token=token,
                    repo=repo,
                )
                if not isinstance(comments, list) or len(comments) > size:
                    raise ValueError("invalid-comment-list")
                seen += len(comments)
                if seen > MAX_COMMENT_ROWS:
                    raise ValueError("comment-list-too-large")
                if any(
                    isinstance(item, dict)
                    and isinstance(item.get("body"), str)
                    and isinstance(item.get("user"), dict)
                    and item["user"].get("login") in TRUSTED_COMMENT_AUTHORS
                    and marker in item["body"]
                    for item in comments
                ):
                    return True
                if len(comments) < size:
                    return False
            raise ValueError("comment-list-too-large")
        except ValueError as exc:
            if str(exc) == "GitHub response too large":
                continue
            raise
    raise ValueError("GitHub response too large")


class HandoffCoverageError(ValueError):
    """Only bounded comment-history failures; other errors remain fatal."""
    def __init__(self, added, blocked):
        self.added = added
        self.blocked = tuple(blocked)
        super().__init__(self.blocked[0][1])


def coordinate(*, token, repo, requester=github_request, limit=MAX_PER_RUN):
    if not token or repo != REPO or type(limit) is not int or not 1 <= limit <= MAX_PER_RUN:
        raise ValueError("configuration-denied")
    cases = verified_cases(open_issue_rows(token=token, repo=repo, requester=requester))
    added = 0
    blocked = []
    for number, code in cases:
        if added >= limit:
            break
        try:
            if trusted_handoff_exists(number=number, code=code, token=token,
                                      repo=repo, requester=requester):
                continue
        except ValueError as exc:
            if str(exc) not in ("comment-list-too-large", "GitHub response too large"):
                raise
            # A partial history is never proof of absence. Isolate this case
            # without publishing a duplicate or starving the remaining cases.
            blocked.append((number, str(exc)))
            continue
        requester("POST", f"/issues/{number}/comments", token=token, repo=repo,
                  data={"body": handoff(code, number)})
        added += 1
    if blocked:
        raise HandoffCoverageError(added, blocked)
    return added


def main():
    try:
        count = coordinate(token=os.environ.get("GITHUB_TOKEN"),
                           repo=os.environ.get("GITHUB_REPOSITORY"))
        print("Bob AI handoffs created: " + str(count))
    except HandoffCoverageError as exc:
        print("Bob AI handoffs partial: created=" + str(exc.added)
              + " blocked=" + str(len(exc.blocked)), file=sys.stderr)
        # Still a degraded run; never present partial coverage as recovery.
        sys.exit(1)
    except Exception:
        # No raw headers, tokens, private diagnostic text or exception dumps.
        print("Bob AI handoff unavailable (watchdog remains independent).", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
