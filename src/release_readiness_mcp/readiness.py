"""Evaluate required checks and save an evidence brief."""

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .models import Assessment, CheckEvidence, CheckRun, Policy, SavedBrief
from .sources import EvidenceError, EvidenceSource

FAILED = {"failure", "timed_out", "cancelled", "action_required", "startup_failure", "stale"}
RUNNING = {"queued", "in_progress", "waiting", "pending", "requested"}


def latest_runs(runs: list[CheckRun], commit: str) -> dict[tuple[str, str], CheckRun]:
    result = {}
    for run in sorted(runs, key=lambda run: run.id):
        if run.head == commit:
            result[run.app, run.name] = run
    return result


def check_status(run: CheckRun):
    if run.status in RUNNING:
        return "running"
    if run.status == "completed":
        if run.conclusion == "success":
            return "passed"
        if run.conclusion in FAILED:
            return "failed"
    return "unknown"


def assess(policy: Policy, source: EvidenceSource, number: int) -> Assessment:
    pull = source.pull(number)
    if pull.number != number:
        raise EvidenceError("GitHub returned a different pull request number.")
    current = latest_runs(source.checks(number, pull.head), pull.head)
    historical = {}
    if any((item.app, item.name) not in current for item in policy.required_checks):
        earlier = source.previous(pull)
        if earlier and earlier != pull.head:
            historical = latest_runs(source.checks(number, earlier), earlier)

    pr_url = f"https://github.com/{policy.repository}/pull/{number}"
    checks = []
    for item in policy.required_checks:
        key = item.app, item.name
        run = current.get(key)
        if run:
            result = check_status(run)
        elif key in historical and check_status(historical[key]) == "passed":
            run = historical[key]
            result = "stale"
        else:
            result = "missing"
        checks.append(CheckEvidence(
            name=item.name, app=item.app, result=result,
            commit=run.head if run else None,
            conclusion=run.conclusion if run else None,
            url=f"{pr_url}/checks?check_run_id={run.id}" if run else None,
        ))

    if source.pull(number) != pull:
        raise EvidenceError("The pull request changed during assessment. Run the assessment again.")

    results = {check.result for check in checks}
    reasons = []
    if pull.state != "open":
        reasons.append("The pull request is closed.")
    if pull.draft:
        reasons.append("The pull request is a draft.")
    if "failed" in results:
        reasons.append("One or more required checks failed on the current commit.")
    if reasons:
        decision = "blocked"
    elif results & {"missing", "stale", "unknown"}:
        decision = "insufficient_evidence"
    elif "running" in results:
        decision = "pending"
    else:
        decision = "ready"
    for result, reason in (
        ("running", "Required checks are still running."),
        ("missing", "Required checks are missing on the current commit."),
        ("stale", "An older commit passed checks that lack a current result."),
        ("unknown", "A required check has no recognized passing result."),
    ):
        if result in results:
            reasons.append(reason)
    if decision == "ready":
        reasons.append("Every required check passed on the current commit.")
    data = {
        "source": source.mode, "repository": policy.repository, "pull_request": number,
        "pull_request_url": pr_url, "head": pull.head, "decision": decision, "reasons": reasons,
        "checks": [check.model_dump(mode="json") for check in checks],
    }
    assessment_id = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return Assessment(assessment_id=assessment_id, **data)


def markdown(result: Assessment) -> str:
    lines = [
        f"# Release brief for {result.repository} #{result.pull_request}", "",
        f"- Decision: **{result.decision.replace('_', ' ')}**",
        f"- Assessed commit: [{result.head[:12]}](https://github.com/{result.repository}/commit/{result.head})",
        f"- Pull request: [Open on GitHub]({result.pull_request_url})",
        f"- Evidence source: {result.source}", "",
    ]
    if result.source == "fixture":
        lines.extend(["This brief uses synthetic fixture data. Its GitHub links are illustrative.", ""])
    lines.extend(f"- {reason}" for reason in result.reasons)
    lines.extend(["", "| Required check | GitHub App | Result | Evidence |", "|---|---|---|---|"])
    for check in result.checks:
        name = " ".join(check.name.split()).replace("|", r"\|").replace("<", "&lt;").replace(">", "&gt;")
        evidence = f"[{check.commit[:12]}]({check.url})" if check.url and check.commit else "No matching check"
        lines.append(f"| {name} | {check.app} | {check.result} | {evidence} |")
    lines.extend(["", "This brief evaluates the configured CI checklist. A human makes the release decision.", ""])
    return "\n".join(lines)


def save_brief(result: Assessment, directory: Path) -> SavedBrief:
    directory.mkdir(parents=True, exist_ok=True)
    label = result.repository.replace("/", "-")
    path = directory / f"{label}-pr-{result.pull_request}-{result.assessment_id[:16]}.md"
    temp = None
    try:
        with NamedTemporaryFile(dir=directory, mode="w", encoding="utf-8", newline="\n", delete=False) as output:
            temp = Path(output.name)
            output.write(markdown(result))
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return SavedBrief(assessment_id=result.assessment_id, path=str(path))
