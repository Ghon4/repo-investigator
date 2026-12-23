"""S4 Red: the test that fails on the pinned commit for the right reason."""

from __future__ import annotations

from pathlib import Path

from ..candidates import Candidate
from ..errors import StopRun
from ..testwriter import (
    build_test,
    compare_suites,
    guard_test,
    place_test,
    run_one,
    suite_counts,
)
from . import Context, StageOutcome


def run(ctx: Context) -> StageOutcome:
    repo_json = ctx.stage_json("s0", "repo")
    static = ctx.stage_json("s1", "static") or {}
    if not repo_json:
        raise StopRun("s4", "the intake record is missing")
    candidate = _candidate(ctx)
    if candidate is None:
        raise StopRun("s4", "there is no candidate to write a test for")

    root = ctx.run.work_dir / "repo"
    execute = bool(ctx.options.get("execute"))
    command = (repo_json.get("test_command") or {}).get("cmd")

    given = ctx.options.get("test_file")
    if given:
        data = {
            "path": ctx.options.get("test_path") or _default_path(command, candidate),
            "content": Path(given).read_text(encoding="utf-8"),
            "test_name": candidate.title,
            "expectation": "supplied for this run",
        }
        note = {"source": str(given)}
    else:
        if ctx.model is None:
            raise StopRun("s4", "no model, so no test can be written")
        repro = _reproduction(ctx)
        data, note = build_test(ctx.model, candidate, static, repo_json, root, repro)

    problems = guard_test(data["path"], data["content"], command)
    if problems:
        ctx.write_stage_json("s4", "test-rejected", {"problems": problems, "test": data})
        raise StopRun("s4", "the test breaks the rules: " + "; ".join(problems[:3]))

    before = _before(ctx, root, repo_json, command, execute)
    target = place_test(root, data["path"], data["content"])
    outputs = [ctx.write_stage_text("s4", "red-test" + Path(data["path"]).suffix, data["content"])]

    red = run_one(root, data["path"], command or "", execute=execute)
    after = suite_counts(root, command, execute=execute) if execute else {"status": "not_run"}
    comparison = compare_suites(before, after)

    proof = {
        "candidate": candidate.id,
        "test_path": data["path"],
        "test_name": data.get("test_name"),
        "expectation": data.get("expectation"),
        "red": red.to_dict(),
        "suite_before": before,
        "suite_after": after,
        "comparison": comparison,
        "note": note,
    }
    outputs.append(ctx.write_stage_json("s4", "red", proof))

    checks = {
        "test_path": data["path"],
        "red": red.status,
        "failed": red.failed,
        "errors": red.errors,
        "suite_comparison": comparison.get("status"),
        "new_failures": len(comparison.get("new_failures") or []),
    }
    if red.status == "red" and comparison.get("status") == "blocked":
        return StageOutcome(status="done", outputs=outputs, checks=checks)
    if red.status == "not_run":
        return StageOutcome(status="stopped", reason=red.reason, outputs=outputs, checks=checks)
    if red.status == "passed":
        return StageOutcome(
            status="stopped",
            reason="the test passes on the pinned commit, so the hypothesis is wrong",
            outputs=outputs, checks=checks,
        )
    if red.status == "wrong_reason":
        return StageOutcome(status="stopped", reason=red.reason, outputs=outputs, checks=checks)
    return StageOutcome(
        status="stopped",
        reason=f"the suite comparison is {comparison.get('status')}: "
        + (comparison.get("reason") or "no new failure came from the new test"),
        outputs=outputs, checks=checks,
    )


def _before(ctx: Context, root: Path, repo_json: dict, command: str | None, execute: bool) -> dict:
    baseline = repo_json.get("baseline") or {}
    if baseline.get("status") == "ran":
        return {
            "status": "ran",
            "counts": baseline.get("counts") or {},
            "failed": [item.get("test") for item in baseline.get("failed_tests") or []],
            "source": "the baseline taken at intake",
        }
    if not execute:
        return {"status": "not_run", "reason": "the suite runs in the CI job container only"}
    return suite_counts(root, command, execute=True)


def _candidate(ctx: Context) -> Candidate | None:
    given = ctx.options.get("candidate")
    if given:
        data = dict(given)
        data.pop("bar", None)
        data.pop("verdict", None)
        return Candidate(**data)
    payload = ctx.stage_json("s2", "candidates") or {}
    clearing = set(payload.get("clearing") or [])
    for item in payload.get("candidates") or []:
        if item.get("id") in clearing:
            data = dict(item)
            data.pop("bar", None)
            data.pop("verdict", None)
            return Candidate(**data)
    return None


def _reproduction(ctx: Context) -> str:
    proof = ctx.stage_json("s3", "proof") or {}
    for path in (ctx.run.path / "stages/s3").glob("repro_*") if (ctx.run.path / "stages/s3").is_dir() else []:
        if path.suffix in (".dart", ".py"):
            return path.read_text(encoding="utf-8")
    return str(proof.get("explanation") or "")


def _default_path(command: str | None, candidate: Candidate) -> str:
    from ..testwriter import expected_path_shape

    folder, suffix = expected_path_shape(command)
    stem = candidate.id.replace("-", "_")
    if suffix.startswith("_"):
        return f"{folder}/{stem}{suffix}"
    return f"{folder}/test_{stem}.py"
