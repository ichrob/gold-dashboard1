"""Bind existing GitHub CI evidence to an exact integrated PR; no approval."""
import re

REPO = "ichrob/gold-dashboard1"
WORKFLOWS = {369407098: ".github/workflows/ci.yml",
             411543479: ".github/workflows/bob-repair-evidence-gate.yml"}
SHA = re.compile(r"[0-9a-f]{40}")


def verify_ci(pr, comparison, runs, *, current_main, inventory_complete):
    """Use trusted API snapshots, never PR comments or model-provided records.

    The caller must collect the complete bounded workflow-run inventory and
    prove the trusted workflow/configuration and current base independently.
    Passing CI is not a security review or an authorization to approve.
    """
    head, base = pr["head_sha"], pr["base_sha"]
    if (not all(isinstance(x, str) and SHA.fullmatch(x) for x in (head, base, current_main)) or
            pr["state"] != "open" or pr.get("draft") is not False or
            pr["base"] != "main" or pr["head_repo_full_name"] != REPO or
            base != current_main or head == base):
        raise ValueError("stale-or-untrusted-pr")
    if (comparison["base_commit"]["sha"] != current_main or
            comparison["head"] != head or comparison["behind_by"] != 0 or
            comparison["merge_base_commit"]["sha"] != current_main or
            comparison["status"] != "ahead"):
        raise ValueError("base-not-integrated")
    if inventory_complete is not True or not isinstance(runs, list) or not 1 <= len(runs) <= 100:
        raise ValueError("incomplete-ci-inventory")
    selected = {}
    ids = set()
    for r in runs:
        workflow = r.get("workflow_id")
        if workflow not in WORKFLOWS:
            continue
        run_id = r["id"]
        if (type(run_id) is not int or run_id <= 0 or run_id in ids or
                r["path"] != WORKFLOWS[workflow] or r["event"] != "pull_request" or
                r["head_sha"] != head or r["head_repository"]["full_name"] != REPO or
                r["repository"]["full_name"] != REPO):
            raise ValueError("untrusted-ci-run")
        ids.add(run_id)
        bindings = [p for p in r["pull_requests"] if p["number"] == pr["number"]]
        if (len(bindings) != 1 or bindings[0]["head"]["sha"] != head or
                bindings[0]["base"]["sha"] != base):
            raise ValueError("ci-revision-mismatch")
        if workflow not in selected or run_id > selected[workflow]["id"]:
            selected[workflow] = r
    if set(selected) != set(WORKFLOWS) or any(
            r["status"] != "completed" or r["conclusion"] != "success" for r in selected.values()):
        raise ValueError("required-ci-not-green")
    return {"head": head, "base": base, "ci_bound": True,
            "run_ids": sorted(r["id"] for r in selected.values()),
            "approval": False, "independent_review_required": True}
