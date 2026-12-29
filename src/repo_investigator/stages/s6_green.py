"""S6 Green: the suite no worse than the baseline, with the diff still inside the cap."""

from __future__ import annotations

from pathlib import Path

from .. import coverage, diffcap
from ..errors import StopRun
from ..testwriter import compare_suites, suite_counts
from . import Context, StageOutcome


def run(ctx: Context) -> StageOutcome:
    red = ctx.stage_json("s4", "red")
    fix = ctx.stage_json("s5", "fix")
    repo_json = ctx.stage_json("s0", "repo")
    if not red or not fix:
        raise StopRun("s6", "the red run or the fix is missing")
    root = ctx.run.work_dir / "repo"
    execute = bool(ctx.options.get("execute"))
    command = (repo_json.get("test_command") or {}).get("cmd")

    after = suite_counts(root, command, execute=execute)
    comparison = compare_suites(red.get("suite_before") or {}, after)
    gate = (repo_json or {}).get("coverage_gate") or {}
    measured = coverage.measure(root, command, gate, execute=execute)
    patch_path = ctx.run.path / "stages/s5/diff.patch"
    live = (
        diffcap.check(patch_path.read_text(encoding="utf-8"))
        if patch_path.is_file()
        else fix.get("cap") or {}
    )

    outputs = [
        ctx.write_stage_text("s6", "suite-before.txt", _counts(red.get("suite_before") or {})),
        ctx.write_stage_text("s6", "suite-after.txt", _counts(after)),
        ctx.write_stage_text("s6", "green.txt", _page(fix, comparison, live, measured)),
    ]
    proof = {
        "suite_before": red.get("suite_before"),
        "suite_after": after,
        "comparison": comparison,
        "coverage": measured,
        "cap": live,
        "red_test": fix.get("red_after"),
    }
    outputs.append(ctx.write_stage_json("s6", "green", proof))

    checks = {
        "red_test": (fix.get("red_after") or {}).get("status"),
        "suite_comparison": comparison.get("status"),
        "new_failures": len(comparison.get("new_failures") or []),
        "cap_ok": live.get("ok"),
        "changed_lines": live.get("changed_lines"),
        "coverage": measured.get("status"),
        "coverage_percent": measured.get("percent"),
        "coverage_minimum": measured.get("minimum"),
    }
    if (fix.get("red_after") or {}).get("status") != "passed":
        return StageOutcome(
            status="stopped", reason="the red test is not passing", outputs=outputs, checks=checks
        )
    if comparison.get("status") == "unavailable":
        return StageOutcome(
            status="stopped",
            reason="the suite comparison is unavailable: " + str(comparison.get("reason")),
            outputs=outputs, checks=checks,
        )
    if comparison.get("status") == "blocked":
        return StageOutcome(
            status="stopped",
            reason="the change adds failures: " + ", ".join(comparison.get("new_failures") or [])[:200],
            outputs=outputs, checks=checks,
        )
    if not live.get("ok", True):
        return StageOutcome(
            status="stopped", reason="the diff is outside the cap", outputs=outputs, checks=checks
        )
    if measured.get("status") == "ran" and measured.get("ok") is False:
        return StageOutcome(
            status="stopped",
            reason=(
                f"the coverage is {measured.get('percent')}% and the repository's own gate is "
                f"{measured.get('minimum')}% ({measured.get('source')})"
            ),
            outputs=outputs,
            checks=checks,
        )
    return StageOutcome(status="done", outputs=outputs, checks=checks)


def _coverage_line(measured: dict) -> str:
    if measured.get("status") != "ran":
        return f"{measured.get('status')} — {measured.get('reason') or 'no coverage gate'}"
    return (
        f"{measured.get('percent')}% against the repository's own minimum of "
        f"{measured.get('minimum')}% ({measured.get('source')})"
    )


def _counts(suite: dict) -> str:
    counts = suite.get("counts") or {}
    return (
        f"status: {suite.get('status')}\n"
        f"passed: {counts.get('passed')}\nfailed: {counts.get('failed')}\n"
        f"errors: {counts.get('errors')}\nskipped: {counts.get('skipped')}\n"
        f"failed tests: {', '.join(suite.get('failed') or []) or 'none'}\n"
    )


def _page(fix: dict, comparison: dict, cap: dict, measured: dict) -> str:
    red = fix.get("red_after") or {}
    return "\n".join(
        [
            "# Green",
            "",
            f"- the red test: {red.get('status')} — {red.get('reason')}",
            f"- the suite: {comparison.get('status')}",
            f"- new failures: {', '.join(comparison.get('new_failures') or []) or 'none'}",
            f"- failures that were already there: {', '.join(comparison.get('known_failures') or []) or 'none'}",
            f"- the diff: {cap.get('changed_lines')} lines across {len(cap.get('files') or [])} file(s), "
            + ("inside the cap" if cap.get("ok") else "over the cap"),
            f"- the coverage: {_coverage_line(measured)}",
            "",
        ]
    )
