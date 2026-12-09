"""Independent scheduled release observation, never a push-time Render gate.

Only public GitHub CI metadata and public read-only Render /health are used.
No API credentials are sent to Render; no private market or broker data.
"""
from datetime import datetime, timezone
import json
import os
import re
import sys
from urllib.request import Request, urlopen

from tools.bob_release_verify import HEALTH_URLS, SHA, read_health, verify

REPO = "ichrob/gold-dashboard1"
API = "https://api.github.com/repos/" + REPO
GRACE_SECONDS = 30 * 60
CI_RUNS_PER_PAGE = 5
COMPARE_MAX_COMMITS = 50
COMPARE_FILE_LIMIT = 300
RENDER_EXTERNAL_ONLY_PREFIXES = ("ops/runtime-observer/",)
# Explicit external execution paths, not an unrestricted ops/ prefix.
# Mixed releases also require the marked main tip and a complete comparison
# against the common healthy live build.
RENDER_MARKED_EXTERNAL_FILES = frozenset((
    "ops/aiven-cache/build.mjs",
    "ops/aiven-cache/package-lock.json",
    "ops/aiven-cache/package.json",
    "ops/aiven-cache/worker.mjs",
    "ops/aiven-cache/wrangler.jsonc",
    "ops/aiven-read-check/package.json",
    "ops/aiven-read-check/worker.mjs",
    "ops/aiven-read-check/wrangler.jsonc",
    "ops/aiven-results/bootstrap.sql",
    "ops/aiven-results/classic-controls.mjs",
    "ops/aiven-results/classic-controls.test.mjs",
    "ops/aiven-results/ingest.mjs",
    "ops/aiven-results/package-lock.json",
    "ops/aiven-results/package.json",
    "ops/aiven-results/wrangler.jsonc",
    "ops/oracle_a1_retry/worker.js",
    "ops/oracle_a1_retry/worker.test.mjs",
    "ops/research-coverage/job-auth.mjs",
    "ops/research-coverage/published-days.sql",
    "ops/research-coverage/test_published_days.py",
    "ops/research-coverage/worker.mjs",
    "ops/research-coverage/worker.test.mjs",
    "ops/research-coverage/wrangler.jsonc",
    "ops/source-state/worker.mjs",
    "ops/source-state/xaus.test.mjs",
    "ops/research-dispatch/worker.mjs",
    "ops/research-dispatch/worker.test.mjs",
))
# Root/shared modules require an exact audited resulting blob, not a filename
# exception. Future revisions of these files must be reviewed again.
RENDER_MARKED_PINNED_BLOBS = {
    ".github/workflows/bob-aiven-service-status.yml": "f5aae221192abf3b6180163ff7891591a5a95cdf",
    "aiven_service_status.py": "9d9160653a9a1955e1ad8c4ca30eab99c0ee5c64",
    "history_turso_index.py": "958c6d149824fafa0fd931c6002fe8c0197487ec",
}
ANDROID_KOTLIN_SOURCE = re.compile(
    r"android_companion/app/src/(?:main|test|androidTest)/java/(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+\.kt"
)


def utc_time(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except ValueError:
        return None


def classify(main_sha, ci_runs, scanner, push, now, grace_seconds=GRACE_SECONDS,
             main_created_at=None):
    """verified, pending or failed; no success for a stale or unknown SHA."""
    if not isinstance(main_sha, str) or SHA.fullmatch(main_sha) is None:
        return {"state": "failed", "reason": "invalid-main-sha"}
    matching = [r for r in (ci_runs if isinstance(ci_runs, list) else [])
                if isinstance(r, dict) and r.get("head_sha") == main_sha
                and r.get("event") == "push" and r.get("name") == "Bob CI"]
    if not matching:
        stamped = utc_time(main_created_at)
        if stamped is None or not isinstance(now, datetime) or now.tzinfo is None:
            return {"state": "failed", "reason": "no-ci-evidence"}
        seconds = (now.astimezone(timezone.utc) - stamped).total_seconds()
        if seconds < -60:
            return {"state": "failed", "reason": "ci-time-in-future"}
        return {"state": "pending" if seconds <= grace_seconds else "failed",
                "reason": "no-ci-evidence"}
    matching.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
    ci = matching[0]
    success = ci.get("status") == "completed" and ci.get("conclusion") == "success"
    time_field = "updated_at" if success else "created_at"
    stamped = utc_time(ci.get(time_field))
    if stamped is None or not isinstance(now, datetime) or now.tzinfo is None:
        return {"state": "failed", "reason": "ci-time-unknown"}
    seconds = (now.astimezone(timezone.utc) - stamped).total_seconds()
    if seconds < -60:
        return {"state": "failed", "reason": "ci-time-in-future"}
    in_grace = -60 <= seconds <= grace_seconds
    if not success and ci.get("status") == "completed":
        return {"state": "failed", "reason": "ci-not-green"}
    if not success:
        return {"state": "pending" if in_grace else "failed",
                "reason": "ci-not-green"}
    both_ok, states = verify(main_sha, scanner, push)
    if both_ok:
        return {"state": "verified", "reason": "exact-healthy-builds", "services": states}
    return {"state": "pending" if in_grace else "failed",
            "reason": "build-or-health-unconfirmed", "services": states}


def github_json(path):
    # Restrict requests to the fixed GitHub repository API. Never print tokens.
    compare = re.fullmatch(
        r"/compare/([a-f0-9]{40})\.\.\.([a-f0-9]{40})", path or "")
    if (not isinstance(path, str) or not path.startswith("/") or "//" in path
            or (".." in path and compare is None)):
        raise ValueError("Invalid API path")
    headers = {"Accept": "application/vnd.github+json",
               "User-Agent": "bob-post-deploy-check", "Cache-Control": "no-store"}
    token = os.getenv("GH_TOKEN", "")
    if token:
        headers["Authorization"] = "Bearer " + token
    with urlopen(Request(API + path, headers=headers), timeout=20) as response:
        raw = response.read(262145)
        if len(raw) > 262144:
            raise ValueError("Oversized GitHub response")
        return json.loads(raw)


def render_neutral_evidence(main_sha, scanner, push):
    """Classify a complete render-neutral source scope, not a deploy receipt.

    Unknown, incomplete or oversized comparisons remain fail-closed. The
    source-scope exception must never be treated as a live smoke success.
    """
    if not isinstance(main_sha, str) or SHA.fullmatch(main_sha) is None:
        return None
    live_sha = scanner.get("build") if isinstance(scanner, dict) else None
    if (scanner.get("status") != "ok" if isinstance(scanner, dict) else True):
        return None
    if not isinstance(push, dict) or push.get("ok") is not True:
        return None
    if SHA.fullmatch(live_sha or "") is None or push.get("build") != live_sha:
        return None
    if live_sha == main_sha:
        return None
    try:
        comparison = github_json("/compare/" + live_sha + "..." + main_sha)
    except Exception:
        return None
    if not isinstance(comparison, dict) or comparison.get("status") != "ahead":
        return None
    ahead = comparison.get("ahead_by")
    commits = comparison.get("commits")
    files = comparison.get("files")
    if (not isinstance(ahead, int) or not 1 <= ahead <= COMPARE_MAX_COMMITS
            or not isinstance(commits, list) or len(commits) != ahead
            or not isinstance(files, list) or not 1 <= len(files) < COMPARE_FILE_LIMIT):
        return None
    base = comparison.get("base_commit")
    merge_base = comparison.get("merge_base_commit")
    if (not isinstance(base, dict) or base.get("sha") != live_sha
            or not isinstance(merge_base, dict) or merge_base.get("sha") != live_sha):
        return None
    paths = []
    names = set()
    for item in files:
        if not isinstance(item, dict):
            return None
        path, status = item.get("filename"), item.get("status")
        if (not isinstance(path, str) or not path or path in names
                or not isinstance(status, str)
                or status not in {"added", "modified", "removed", "renamed"}):
            return None
        names.add(path)
        paths.append(path)
        if status == "renamed" or item.get("previous_filename") is not None:
            previous = item.get("previous_filename")
            if not isinstance(previous, str) or not previous:
                return None
            paths.append(previous)
        if path in RENDER_MARKED_PINNED_BLOBS:
            if (status not in {"added", "modified"}
                    or item.get("previous_filename") is not None
                    or item.get("sha") != RENDER_MARKED_PINNED_BLOBS[path]):
                return None
    # Preserve the original independently isolated runtime-observer exception.
    if not all(path.startswith(RENDER_EXTERNAL_ONLY_PREFIXES) for path in paths):
        # Only the exact final main commit can mark a render-neutral release.
        # An earlier marker cannot explain a subsequent unmarked change.
        tip = commits[-1]
        if not isinstance(tip, dict) or tip.get("sha") != main_sha:
            return None
        commit = tip.get("commit")
        message = commit.get("message") if isinstance(commit, dict) else None
        if not isinstance(message, str) or "[skip render]" not in message.split("\n", 1)[0]:
            return None
        # A rename out of a pinned shared module cannot be justified by the
        # destination's scope. Its resulting original blob would be absent.
        if any(item.get("previous_filename") in RENDER_MARKED_PINNED_BLOBS
               for item in files):
            return None
        if not all(path.startswith(RENDER_EXTERNAL_ONLY_PREFIXES)
                   or ANDROID_KOTLIN_SOURCE.fullmatch(path)
                   or path in RENDER_MARKED_EXTERNAL_FILES
                   or path in RENDER_MARKED_PINNED_BLOBS
                   for path in paths):
            return None
    return {"liveBuild": live_sha, "commits": ahead, "changedFiles": len(files)}


def read_ci_evidence():
    """Read only the few newest push runs needed for the current main SHA.

    A full 30-run Actions payload exceeds the deliberately small response cap.
    The endpoint is already restricted to main push runs, so five newest runs
    cover the current head and a small amount of deploy/CI overlap.
    """
    main_sha = github_json("/git/ref/heads/main")["object"]["sha"]
    commits = github_json("/commits?sha=" + main_sha + "&per_page=1")
    main_created_at = None
    if (isinstance(commits, list) and commits
            and isinstance(commits[0], dict) and commits[0].get("sha") == main_sha):
        commit = commits[0].get("commit")
        committer = commit.get("committer") if isinstance(commit, dict) else None
        if isinstance(committer, dict):
            main_created_at = committer.get("date")
    ci_runs = github_json(
        "/actions/workflows/ci.yml/runs?branch=main&event=push&per_page="
        + str(CI_RUNS_PER_PAGE)
    )["workflow_runs"]
    return main_sha, main_created_at, ci_runs


def run(github_actions=False):
    checked = datetime.now(timezone.utc)
    try:
        main_sha, main_created_at, ci_runs = read_ci_evidence()
    except Exception as exc:
        result = {"state": "failed", "reason": "github-read-unavailable",
                  "errorType": type(exc).__name__}
    else:
        health = {}
        for name, url in HEALTH_URLS.items():
            try:
                health[name] = read_health(url)
            except Exception:
                health[name] = None
        result = classify(main_sha, ci_runs, health["scanner"], health["push"], checked,
                          main_created_at=main_created_at)
        if (result.get("reason") == "build-or-health-unconfirmed"
                and result.get("state") in {"pending", "failed"}):
            neutral = render_neutral_evidence(main_sha, health["scanner"], health["push"])
            if neutral is not None:
                result = {"state": "not-required",
                          "reason": "render-deploy-not-required-external-only",
                          "renderScope": neutral}
        result["commit"] = main_sha[:12] if isinstance(main_sha, str) else "unknown"
    result["checkedAt"] = checked.isoformat()
    print(json.dumps(result, sort_keys=True))
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as output:
            output.write("### Bob Post-Deploy (unabhängige Kontrolle)\n"
                         + "Status: **" + result["state"] + "**\n\n"
                         + "Grund: " + result["reason"] + "\n\n"
                         + "Prüfzeit UTC: " + result["checkedAt"] + "\n")
    # A scheduled observation can attach to a not-yet-deployed main commit.
    # It must not create a failing pre-deploy check for a bounded pending state.
    # The explicit output keeps all actual deployed-code tests skipped until
    # exact health/build verification succeeds. CLI pending remains nonzero.
    output_path = os.getenv("GITHUB_OUTPUT") if github_actions else None
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output:
            output.write("state=" + result["state"] + "\n")
    return {"verified": 0, "not-required": 0,
            "pending": 0 if github_actions else 2, "failed": 1}[result["state"]]


if __name__ == "__main__":
    sys.exit(run(github_actions="--github-actions" in sys.argv[1:]))

