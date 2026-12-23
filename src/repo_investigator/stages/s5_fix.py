"""S5 Fix: apply the smallest change that turns the red test green."""

from __future__ import annotations

from pathlib import Path

from .. import diffcap, fixer
from ..candidates import Candidate
from ..errors import StopRun
from ..testwriter import run_one
from . import Context, StageOutcome


def run(ctx: Context) -> StageOutcome:
    red = ctx.stage_json("s4", "red")
    repo_json = ctx.stage_json("s0", "repo")
    if not red:
        raise StopRun("s5", "there is no red run to fix")
    candidate = _candidate(ctx)
    if candidate is None:
        raise StopRun("s5", "there is no candidate to fix")
    test_path = red.get("test_path") or ""
    command = (repo_json.get("test_command") or {}).get("cmd")
    root = ctx.run.work_dir / "repo"
    execute = bool(ctx.options.get("execute"))

    test_file = _test_text(ctx)
    if not test_file:
        raise StopRun("s5", "the red test is not on disk")

    patch_file = ctx.options.get("patch_file")
    note: dict = {}
    if patch_file:
        patch = Path(patch_file).read_text(encoding="utf-8")
        cap = diffcap.check(patch)
        if not cap["ok"]:
            ctx.write_stage_json("s5", "fix-rejected", {"cap": cap, "patch": patch})
            raise StopRun("s5", "the patch is outside the cap: " + "; ".join(cap["problems"]))
        applied = fixer.apply_patch(root, patch) if execute else {"ok": False, "stderr": "not applied here"}
        note = {"source": str(patch_file), "applied": applied}
        if execute and not applied.get("ok"):
            ctx.write_stage_json("s5", "fix-rejected", {"patch": patch, "applied": applied})
            raise StopRun("s5", "the patch did not apply: " + str(applied.get("stderr") or "")[:300])
        touched = cap["files"]
    else:
        if ctx.model is None:
            raise StopRun("s5", "no model, so no fix can be written")
        allowed = {path for path in candidate.where} | _module_files(ctx, candidate)
        files = fixer.read_files(root, sorted(allowed))
        if not files:
            raise StopRun("s5", "the files the candidate names are not on disk")
        data, note = fixer.build_fix(ctx.model, candidate, test_path, test_file, files)
        changes = {item["path"]: item["content"] for item in data.get("files") or []}
        edits = fixer.test_edits(changes, test_path)
        if edits:
            raise StopRun("s5", "the fix tries to edit the test: " + ", ".join(edits))
        patch = fixer.make_patch(root, changes)
        cap = diffcap.check(patch)
        if not cap["ok"]:
            ctx.write_stage_json("s5", "fix-rejected", {"cap": cap, "patch": patch, "rationale": data.get("rationale")})
            raise StopRun("s5", "the patch is outside the cap: " + "; ".join(cap["problems"]))
        touched = fixer.apply_changes(root, changes) if execute else []
        note = {**note, "rationale": data.get("rationale"), "applied": bool(touched)}

    outputs = [ctx.write_stage_text("s5", "diff.patch", patch)]
    after = run_one(root, test_path, command or "", execute=execute)
    outputs.append(
        ctx.write_stage_text(
            "s5",
            "fix.md",
            _page(candidate, cap, note, after),
        )
    )
    proof = {
        "candidate": candidate.id,
        "test_path": test_path,
        "patch_files": touched,
        "cap": cap,
        "red_after": after.to_dict(),
        "note": note,
    }
    outputs.append(ctx.write_stage_json("s5", "fix", proof))

    checks = {
        "patch_files": len(touched),
        "changed_lines": cap["changed_lines"],
        "cap_ok": cap["ok"],
        "red_after": after.status,
    }
    if after.status == "not_run":
        return StageOutcome(status="stopped", reason=after.reason, outputs=outputs, checks=checks)
    if after.status == "red":
        return StageOutcome(
            status="stopped", reason="the test is still red after the fix", outputs=outputs, checks=checks
        )
    if after.status == "wrong_reason":
        return StageOutcome(status="stopped", reason=after.reason, outputs=outputs, checks=checks)
    return StageOutcome(status="done", outputs=outputs, checks=checks)


def _candidate(ctx: Context) -> Candidate | None:
    given = ctx.options.get("candidate")
    if given:
        data = dict(given)
        data.pop("bar", None)
        data.pop("verdict", None)
        return Candidate(**data)
    return None


def _test_text(ctx: Context) -> str:
    for path in (ctx.run.path / "stages/s4").glob("red-test.*"):
        return path.read_text(encoding="utf-8")
    return ""


def _module_files(ctx: Context, candidate: Candidate) -> set[str]:
    """Sibling files in the same module, so the fix can see them without seeing the repo."""
    static = ctx.stage_json("s1", "static") or {}
    if not candidate.where:
        return set()
    name = ""
    for module in static.get("modules", []):
        if module.get("path") == candidate.where[0]:
            name = module.get("name") or ""
            break
    if not name:
        return set()
    return {
        module["path"]
        for module in static.get("modules", [])
        if (module.get("name") or "").split(".")[0] == name.split(".")[0] and module.get("path")
    }


def _page(candidate: Candidate, cap: dict, note: dict, after) -> str:
    out = [
        f"# Fix: {candidate.title}",
        "",
        f"Changed {cap['changed_lines']} lines across {len(cap['files'])} file(s): "
        + ", ".join(f"`{path}`" for path in cap["files"]),
        "",
        f"Cap: {cap['cap']['lines']} lines, {cap['cap']['files']} files — "
        + ("inside it" if cap["ok"] else "over it"),
        "",
        "## Why the change is right",
        "",
        (note.get("rationale") or "supplied as a patch for this run"),
        "",
        "## The red test afterwards",
        "",
        f"- status: {after.status}",
        f"- {after.reason}",
        "",
    ]
    return "\n".join(out)
