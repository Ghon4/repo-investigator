"""S3 Prove: generate the reproduction, run it on the pinned commit and on another tree."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .. import fixer
from ..candidates import Candidate
from ..errors import StopRun
from ..reproducer import (
    analyze_script,
    resolve_sha,
    build_script,
    clone_comparison,
    guard_script,
    judge,
    latest_release_ref,
    place_script,
    repair_script,
    run_script,
)
from . import Context, StageOutcome


def run(ctx: Context) -> StageOutcome:
    repo_json = ctx.stage_json("s0", "repo")
    static = ctx.stage_json("s1", "static") or {}
    if not repo_json:
        raise StopRun("s3", "the intake record is missing")

    candidate = _candidate(ctx)
    if candidate is None:
        raise StopRun("s3", "there is no candidate to prove")
    if not ctx.options.get("script_file"):
        if not static:
            raise StopRun("s3", "the map is missing, so no reproduction can be written from it")
        if ctx.model is None:
            raise StopRun("s3", "no model, so no reproduction can be written")

    root = ctx.run.work_dir / "repo"
    sha = repo_json.get("pinned_sha") or ""
    execute = bool(ctx.options.get("execute"))

    given_script = ctx.options.get("script_file")
    if given_script:
        data = {
            "language": "dart" if str(given_script).endswith(".dart") else "python",
            "script": Path(given_script).read_text(encoding="utf-8"),
            "marker": ctx.options.get("marker") or "",
            "explanation": "script supplied for this run",
        }
        note = {"usage": {}, "source": str(given_script)}
    else:
        data, note = build_script(ctx.model, candidate, static, repo_json, root)
    language = data["language"]
    marker = data["marker"]
    script = data["script"]
    problems = guard_script(script, language, marker)
    if problems:
        ctx.write_stage_json(
            "s3", "script-rejected", {"candidate": candidate.id, "problems": problems, "script": script}
        )
        raise StopRun("s3", "the generated script breaks the rules: " + "; ".join(problems[:3]))

    name = f"repro_{candidate.id.replace('-', '_')}"
    target, command = place_script(root, script, language, name)
    outputs = [ctx.write_stage_text("s3", f"{name}.{ 'dart' if language == 'dart' else 'py'}", script)]

    prepared = _prepare(root, language, execute, ctx)
    analysis = None
    if not execute:
        analysis = analyze_script(root, target, language)
        if not analysis.ok:
            repaired = repair_script(ctx.model, data, analysis.stdout or analysis.stderr, candidate)
            if repaired.get("script") and repaired.get("language") == language:
                script = repaired["script"]
                marker = repaired.get("marker") or marker
                target, command = place_script(root, script, language, name)
                outputs.append(
                    ctx.write_stage_text("s3", f"{name}.{'dart' if language == 'dart' else 'py'}", script)
                )
                analysis = analyze_script(root, target, language)

    pinned = run_script(
        root, command, execute=execute, extra_path=_python_path(root, language)
    )
    attempts = 1
    if (
        execute
        and ctx.model is not None
        and not pinned.timed_out
        and marker not in (pinned.stdout + pinned.stderr)
        and not pinned.ok
    ):
        repaired = repair_script(
            ctx.model, data, (pinned.stdout or "") + (pinned.stderr or ""), candidate
        )
        if repaired.get("script") and repaired.get("language") == language:
            script = repaired["script"]
            marker = repaired.get("marker") or marker
            outputs.append(
                ctx.write_stage_text("s3", f"{name}.{'dart' if language == 'dart' else 'py'}", script)
            )
            place_script(root, script, language, name)
            pinned = run_script(root, command, execute=True, extra_path=_python_path(root, language))
            attempts = 2

    comparison_ref = ctx.options.get("compare_sha") or ""
    comparison_label = comparison_ref
    comparison = None
    patch_file = ctx.options.get("patch_file")
    if execute and not comparison_ref and patch_file:
        # A defect found on the current tree has no fixed commit to compare with,
        # so the fixed tree is this tree with the fix applied.
        compare_tree = ctx.run.work_dir / "compare"
        try:
            if compare_tree.exists():
                shutil.rmtree(compare_tree)
            shutil.copytree(root, compare_tree)
            applied = fixer.apply_patch(compare_tree, Path(patch_file).read_text(encoding="utf-8"))
            if applied.get("ok"):
                place_script(compare_tree, script, language, name)
                comparison = run_script(
                    compare_tree, command, execute=True,
                    extra_path=_python_path(compare_tree, language),
                )
                comparison_label = "fix: the pinned tree with the fix applied"
            else:
                comparison_label = f"the fix did not apply: {str(applied.get('stderr'))[:120]}"
        except OSError as exc:
            comparison_label = f"could not copy the tree: {exc}"
    if execute and comparison is None:
        if not comparison_ref:
            ref, label = latest_release_ref(root)
            comparison_ref, comparison_label = ref or "", label
        if comparison_ref:
            comparison_ref = resolve_sha(root, comparison_ref)
        if comparison_ref and not comparison_ref.startswith(sha[:12]) and comparison_ref != sha:
            compare_tree = ctx.run.work_dir / "compare"
            try:
                clone_comparison(root, compare_tree, comparison_ref)
                _prepare(compare_tree, language, execute, ctx)
                place_script(compare_tree, script, language, name)
                comparison = run_script(
                    compare_tree, command, execute=True, extra_path=_python_path(compare_tree, language)
                )
            except subprocess.CalledProcessError as exc:
                comparison = None
                comparison_label = f"{comparison_ref} (could not be cloned: {(exc.stderr or '')[:120]})"
        else:
            comparison_label = "the pinned commit is the newest tree"

    verdict, reason = judge(
        pinned, comparison, marker, comparison_label, explicit=bool(ctx.options.get("compare_sha"))
    )
    proof = {
        "candidate": candidate.to_dict(),
        "repo": ctx.repo,
        "pinned_sha": sha,
        "comparison": comparison_label,
        "verdict": verdict,
        "reason": reason,
        "marker": marker,
        "script": f"stages/s3/{name}.{'dart' if language == 'dart' else 'py'}",
        "script_note": note,
        "prepared": prepared,
        "analysis": analysis.to_dict() if analysis else None,
        "pinned_run": pinned.to_dict(),
        "comparison_run": comparison.to_dict() if comparison else None,
        "explanation": data.get("explanation", ""),
        "attempts": attempts,
    }
    outputs.append(ctx.write_stage_json("s3", "proof", proof))

    checks = {
        "candidate": candidate.id,
        "verdict": verdict,
        "pinned_exit": pinned.exit_code,
        "pinned_seconds": round(pinned.seconds, 2),
        "comparison_exit": comparison.exit_code if comparison else None,
        "compared_with": comparison_label,
    }
    if verdict == "proven":
        return StageOutcome(status="done", outputs=outputs, checks=checks)
    return StageOutcome(status="stopped", reason=reason, outputs=outputs, checks=checks)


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


def _python_path(tree: Path, language: str) -> str | None:
    if language != "python":
        return None
    for candidate in (tree / "src", tree):
        if (candidate / "pyproject.toml").exists() or (candidate / "setup.py").exists() or (candidate / "pyproject.toml").exists():
            return str(candidate)
    return str(tree)


def _prepare(tree: Path, language: str, execute: bool, ctx: Context) -> dict:
    """Dart needs its package resolved before a script can be parsed or run."""
    if language != "dart":
        return {"status": "skipped", "reason": "not dart"}
    result = subprocess.run(
        ["dart", "pub", "get"], cwd=str(tree), capture_output=True, text=True, timeout=180
    )
    ctx.run.log(f"s3: dart pub get exit {result.returncode}")
    return {
        "status": "ran" if result.returncode == 0 else "failed",
        "exit_code": result.returncode,
        "tail": (result.stdout or result.stderr or "")[-300:],
    }
