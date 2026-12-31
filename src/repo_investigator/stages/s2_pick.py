"""S2 Pick: collect candidates in order of preference and put them through the bar."""

from __future__ import annotations

from ..candidates import (
    Candidate,
    check_bar,
    dedupe,
    find_contradictions,
    find_disagreements,
    from_failing_test,
    hypothesis_page,
    triage_issues,
)
from ..errors import StopRun
from . import Context, StageOutcome

MAX_CLEARING = 3


def run(ctx: Context) -> StageOutcome:
    static = ctx.stage_json("s1", "static")
    map_json = ctx.stage_json("s1", "map") or {}
    repo_json = ctx.stage_json("s0", "repo")
    if not static or not repo_json:
        raise StopRun("s2", "the map or the intake record is missing")
    if ctx.model is None:
        raise StopRun("s2", "no model, so issues and promises cannot be read")

    root = ctx.run.work_dir / "repo"
    sha = repo_json.get("pinned_sha") or ""
    issues = repo_json.get("issues") or []
    failures = (repo_json.get("baseline") or {}).get("failed_tests") or []

    notes: dict = {}
    collected: list[Candidate] = []

    issue_candidates, notes["issues"] = triage_issues(ctx.model, issues, static, repo_json)
    collected.extend(issue_candidates)

    if failures:
        from_failures = [
            candidate
            for candidate in (from_failing_test(item, index) for index, item in enumerate(failures[:3]))
            if candidate is not None
        ]
        collected.extend(from_failures)
        notes["failing_tests"] = {
            "status": "ran",
            "found": len(failures),
            "usable": len(from_failures),
        }
    else:
        notes["failing_tests"] = {
            "status": "skipped",
            "reason": "the suite reported no failing test"
            if (repo_json.get("baseline") or {}).get("status") == "ran"
            else "the suite did not run here, so nothing is known to fail",
        }

    contradiction_candidates, notes["contradictions"] = find_contradictions(
        ctx.model, static, repo_json, root
    )
    collected.extend(contradiction_candidates)

    disagreement_candidates, notes["disagreements"] = find_disagreements(
        ctx.model, static, repo_json, root
    )
    collected.extend(disagreement_candidates)

    collected = dedupe(collected)
    for candidate in collected:
        check_bar(candidate, static, repo_json)

    clearing = [candidate for candidate in collected if candidate.verdict == "clears"][:MAX_CLEARING]
    rejected = [candidate for candidate in collected if candidate.verdict != "clears"]

    outputs = []
    payload = {
        "repo": ctx.repo,
        "pinned_sha": sha,
        "sources": notes,
        "candidates": [candidate.to_dict() for candidate in collected],
        "clearing": [candidate.id for candidate in clearing],
        "rejected": [{"id": candidate.id, "reason": candidate.reason} for candidate in rejected],
    }
    outputs.append(ctx.write_stage_json("s2", "candidates", payload))

    for index, candidate in enumerate(clearing, start=1):
        outputs.append(
            ctx.write_stage_text(
                "s2", f"candidate-{index}.md", hypothesis_page(candidate, ctx.repo, sha)
            )
        )
    outputs.append(ctx.write_stage_text("s2", "pick.md", _pick_page(ctx.repo, sha, notes, collected, clearing)))

    checks = {
        "issues_read": (notes["issues"] or {}).get("issues_read"),
        "candidates": len(collected),
        "clearing": len(clearing),
        "rejected": len(rejected),
    }
    if not clearing:
        return StageOutcome(
            status="stopped",
            reason="nothing worth a PR here: no candidate cleared the bar",
            outputs=outputs,
            checks=checks,
        )
    return StageOutcome(status="done", outputs=outputs, checks=checks)


def _pick_page(repo: str, sha: str, notes: dict, collected: list, clearing: list) -> str:
    out = [f"# Pick: {repo} @ {sha[:12]}", ""]
    out.append(f"{len(collected)} candidate(s), {len(clearing)} cleared the bar.")
    out.append("")
    out.append("## Where they came from")
    out.append("")
    for source, note in notes.items():
        if note.get("reason"):
            detail = note["reason"]
        elif source == "contradictions":
            detail = f"{note.get('promises_checked', 0)} promises compared, {note.get('found', 0)} contradictions"
        else:
            detail = f"{note.get('found', 0)} found"
        out.append(f"- {source}: {note.get('status')} — {detail}")
    out.append("")
    if clearing:
        out.append("## Clearing the bar")
        out.append("")
        for candidate in clearing:
            out.append(f"- **{candidate.id}** {candidate.title} ({candidate.est_lines} lines, {candidate.est_files} files)")
        out.append("")
    rejected = [candidate for candidate in collected if candidate.verdict != "clears"]
    if rejected:
        out.append("## Rejected, and why")
        out.append("")
        for candidate in rejected:
            out.append(f"- **{candidate.id}** {candidate.title}")
            out.append(f"  - {candidate.reason}")
        out.append("")
    return "\n".join(out)
