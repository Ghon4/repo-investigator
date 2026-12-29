"""S7 Package: the branch, the commit message, the PR body and the case file."""

from __future__ import annotations

from pathlib import Path

from .. import packager, publisher
from ..candidates import Candidate
from ..errors import StopRun
from . import Context, StageOutcome

SECTIONS = [
    "## What was wrong",
    "## How it was proven",
    "## What changed",
    "## How to verify",
]


def run(ctx: Context) -> StageOutcome:
    green = ctx.stage_json("s6", "green")
    red = ctx.stage_json("s4", "red")
    fix = ctx.stage_json("s5", "fix")
    proof = ctx.stage_json("s3", "proof")
    repo_json = ctx.stage_json("s0", "repo")
    if not green or not red or not fix or not proof:
        raise StopRun("s7", "a package needs a finished run: the proof, the red run, the fix and the green run")
    if (green.get("red_test") or {}).get("status") != "passed":
        raise StopRun("s7", "the red test is not passing, so there is nothing to publish")
    if (green.get("comparison") or {}).get("status") != "clean":
        raise StopRun("s7", "the suite is not clean, so there is nothing to publish")
    if not (green.get("cap") or {}).get("ok"):
        raise StopRun("s7", "the diff is outside the cap, so there is nothing to publish")

    candidate = _candidate(ctx)
    if candidate is None:
        raise StopRun("s7", "there is no candidate to package")
    diff_path = ctx.run.path / "stages/s5/diff.patch"
    if not diff_path.is_file():
        raise StopRun("s7", "the diff the fix produced is missing")
    diff = diff_path.read_text(encoding="utf-8")

    root = ctx.run.work_dir / "repo"
    style = packager.style_for_change(root, diff)
    pinned = proof.get("pinned_run") or {}
    comparison = proof.get("comparison_run") or {}
    package = {
        "repo": ctx.repo,
        "title": candidate.title,
        "pinned_sha": proof.get("pinned_sha") or ctx.sha or "",
        "compare_sha": (proof.get("comparison") or "").split(" ")[0] if proof.get("comparison") else "",
        "branch": packager.branch_name(candidate, style),
        "subject": packager.subject_line(candidate, style),
        "style": style,
        "what_is_wrong": _wrong(candidate),
        "what_changed": _changed(candidate, green.get("cap") or {}),
        "diff": diff,
        "proof": {
            "marker": proof.get("marker") or "",
            "before": {"exit_code": pinned.get("exit_code"), "output": _output(pinned)},
            "after": {"exit_code": comparison.get("exit_code"), "output": _output(comparison)},
        },
        "repro_path": proof.get("script") or "",
        "red": red,
        "green": green,
        "cap": green.get("cap") or {},
        "test_command": (repo_json.get("test_command") or {}).get("cmd") or "",
        "case_path": f"case/{ctx.run.id}/index.md",
    }
    body = packager.pr_body(package)
    page = packager.case_page(package)
    published = bool(ctx.options.get("publish"))
    package["published"] = published

    outputs = [
        ctx.write_stage_text("s7", "pr-body.md", body),
        ctx.write_stage_text("s7", "case-file.md", page),
        ctx.write_stage_text("s7", "patch.diff", diff),
        ctx.write_stage_json("s7", "package", package),
    ]
    missing = [section for section in SECTIONS if section not in body]
    checks = {
        "prefix": style.get("prefix") or "",
        "branch": package["branch"],
        "subject": package["subject"],
        "sections": len(SECTIONS) - len(missing),
        "missing_sections": missing,
        "case_file": "stages/s7/case-file.md",
        "pr_body": "stages/s7/pr-body.md",
        "duplicates": "not checked: nothing is opened here",
        "publish": "published" if published else "patch-only",
    }
    if missing:
        return StageOutcome(
            status="stopped", reason="the PR body is missing: " + ", ".join(missing), outputs=outputs, checks=checks
        )
    if not published:
        return StageOutcome(status="done", outputs=outputs, checks=checks)

    # Publishing is only for his own repositories, only with the workflow token,
    # and only when the repository lets that token write.
    client = ctx.options.get("client")
    if client is None:
        raise StopRun("s7", "publishing needs the GitHub client, so this run keeps the patch")
    try:
        publisher.ensure_own_repo(ctx.owner)
        settings = publisher.require_pull_request_permission(client, ctx.owner, ctx.name)
        duplicates = publisher.duplicate_search(
            client, ctx.owner, ctx.name, [candidate.title, candidate.where[0].split("/")[-1]]
        )
        if duplicates.get("matches"):
            ctx.write_stage_json("s7", "duplicates", duplicates)
            raise StopRun(
                "s7",
                "the same fix is already there: "
                + ", ".join(f"#{m['number']} {m['title']}" for m in duplicates["matches"][:3]),
            )
        if publisher.already_on_main(client, ctx.owner, ctx.name, diff).get("status") == "present":
            raise StopRun(
                "s7", "the branch already carries this fix, so a pull request would have nothing to land"
            )
        workflows = publisher.dispatchable_workflows(client, ctx.owner, ctx.name)
        head = publisher.commit_branch(
            root, package["pinned_sha"], package["branch"], package["subject"], _author(proof)
        )
        publisher.push_branch(root, package["branch"], ctx.repo, client.token)
        check = {"ran": False, "conclusion": "no separate check ran", "url": ""}
        if workflows:
            publisher.dispatch(client, ctx.owner, ctx.name, workflows[0]["path"].split("/")[-1],
                               package["branch"])
            check = publisher.wait_for_run(client, ctx.owner, ctx.name, package["branch"])
            check["ran"] = True
        body = packager.pr_body({**package, "check": check})
        opened = publisher.open_pull_request(
            client, ctx.owner, ctx.name, head=package["branch"],
            base=_default_branch(ctx, repo_json), title=package["subject"], body=body,
        )
    except publisher.PublishRefused as exc:
        raise StopRun("s7", str(exc)) from exc

    checks.update({
        "publish": "opened",
        "workflow_permission": settings.get("default"),
        "pull_request": opened.get("url"),
        "commit": head,
        "check_ran": check.get("ran"),
        "check_conclusion": check.get("conclusion"),
        "check_url": check.get("url"),
    })
    ctx.write_stage_json("s7", "publish", {**checks, "duplicates": duplicates, "check": check})
    return StageOutcome(status="done", outputs=outputs, checks=checks)


def _author(proof: dict) -> dict:
    author = (proof.get("pinned_run") or {}).get("author") or {}
    return {
        "name": author.get("name") or "Mohamed Ghoniem",
        "email": author.get("email") or "mohamed.maher.ghoniem@gmail.com",
    }


def _default_branch(ctx: Context, repo_json: dict) -> str:
    return (repo_json or {}).get("default_branch") or "main"


def _wrong(candidate: Candidate) -> str:
    return f"{candidate.summary}\n\nThe right behaviour: {candidate.correct}"


def _changed(candidate: Candidate, cap: dict) -> str:
    files = cap.get("files") or []
    names = ", ".join(f"`{path}`" for path in files)
    return f"{len(files)} file(s): {names}. {candidate.correct}"


def _output(run: dict) -> str:
    text = ((run.get("stdout") or "") + (run.get("stderr") or "")).strip()
    return text[-2000:]


def _candidate(ctx: Context) -> Candidate | None:
    given = ctx.options.get("candidate")
    if not given:
        return None
    data = dict(given)
    data.pop("bar", None)
    data.pop("verdict", None)
    return Candidate(**data)
