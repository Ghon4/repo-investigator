"""S0 Intake: clone the pinned commit and write down what the repo declares."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from .. import coverage, detect, gitrepo, testrunners
from ..errors import StopRun
from ..github import GitHubClient, GitHubError
from . import Context, StageOutcome

MAX_REPO_MB = 120
MAX_FILES = 20_000
BASELINE_TIMEOUT = 900


def run(ctx: Context) -> StageOutcome:
    run = ctx.run
    notes: list[str] = []
    client = GitHubClient()

    try:
        info = client.repo(ctx.owner, ctx.name)
    except GitHubError as exc:
        raise StopRun("s0", f"GitHub API did not answer for {ctx.repo}: {exc}")

    if info.get("archived"):
        _early_stop(ctx, info, "repository is archived")
    size_mb = round((info.get("size") or 0) / 1024, 1)
    if size_mb > MAX_REPO_MB:
        _early_stop(ctx, info, f"repository is {size_mb} MB, over the {MAX_REPO_MB} MB cap")
    if (info.get("size") or 0) == 0 and not info.get("default_branch"):
        _early_stop(ctx, info, "repository looks empty")

    branch = info.get("default_branch") or "main"
    url = info.get("clone_url") or f"https://github.com/{ctx.repo}.git"
    sha = ctx.sha or gitrepo.remote_head(url)
    if not sha:
        raise StopRun("s0", f"cannot read a head commit for {url}")

    clone_dir = run.work_dir / "repo"
    if clone_dir.exists() and any(clone_dir.iterdir()):
        try:
            pinned = gitrepo.head_sha(clone_dir)
            if pinned != sha or not gitrepo.is_clean(clone_dir):
                gitrepo.reset_hard(clone_dir, sha)
                pinned = sha
                notes.append("an existing clone was reset to the pinned commit")
            else:
                notes.append(f"reused the existing clone at {pinned[:12]}")
        except gitrepo.GitError:
            shutil.rmtree(clone_dir)
            notes.append("an unfinished clone was thrown away and taken again")
            pinned = None
    else:
        pinned = None
    if pinned is None:
        try:
            pinned = gitrepo.clone_pinned(clone_dir, url, sha, branch)
        except gitrepo.GitError as exc:
            raise StopRun("s0", f"clone failed: {exc}")
    if pinned != sha:
        notes.append(f"asked for {sha[:12]}, checked out {pinned[:12]}")

    stats = gitrepo.tree_stats(clone_dir)
    if stats["mb"] > MAX_REPO_MB:
        raise StopRun("s0", f"working tree is {stats['mb']} MB, over the {MAX_REPO_MB} MB cap")
    if stats["files"] > MAX_FILES:
        raise StopRun("s0", f"working tree holds {stats['files']} files, over the {MAX_FILES} file cap")

    gitrepo.deepen(clone_dir)
    files = gitrepo.tracked_files(clone_dir)
    licence = detect.detect_license(clone_dir, client.license(ctx.owner, ctx.name))
    contributing = detect.detect_contributing(clone_dir)
    cla = detect.detect_cla(contributing["text"], clone_dir)
    ci = detect.detect_ci(clone_dir)
    runtimes = detect.detect_runtimes(clone_dir)
    dart_package = detect.detect_dart_package(clone_dir)
    test_command = detect.detect_test_command(clone_dir, files)
    languages = detect.language_mix(clone_dir, files)
    labels = detect.detect_issue_labels(client.labels(ctx.owner, ctx.name))
    issue_list = [issue for issue in client.open_issues(ctx.owner, ctx.name, limit=50) if "pull_request" not in issue]

    merged = client.merged_pulls(ctx.owner, ctx.name, wanted=20)
    style = {
        "commit_subjects": gitrepo.commit_subjects(clone_dir, limit=50),
        "merged_pull_titles": [pull.get("title", "") for pull in merged],
        "merged_pull_bodies": [
            {"number": pull.get("number"), "title": pull.get("title"), "body": (pull.get("body") or "")[:1500]}
            for pull in merged
        ],
    }

    coverage_gate = coverage.find_gate(clone_dir, client, ctx.owner, ctx.name)
    baseline = _baseline(ctx, clone_dir, test_command)

    repo_json = {
        "repo": ctx.repo,
        "html_url": info.get("html_url"),
        "description": info.get("description"),
        "default_branch": branch,
        "pinned_sha": pinned,
        "pinned_short": pinned[:12],
        "archived": bool(info.get("archived")),
        "fork": bool(info.get("fork")),
        "stars": info.get("stargazers_count"),
        "size_mb": size_mb,
        "tree": stats,
        "license": licence,
        "cla": cla,
        "contributing": contributing["contributing"],
        "code_of_conduct": contributing["code_of_conduct"],
        "ci": ci,
        "runtimes": runtimes,
        "dart": dart_package,
        "test_command": test_command,
        "coverage_gate": coverage_gate,
        "languages": languages,
        "issue_labels": labels,
        "open_issues": len(issue_list),
        "issues": [
            {
                "number": issue.get("number"),
                "title": issue.get("title"),
                "body": (issue.get("body") or "")[:1500],
                "labels": [label.get("name") for label in issue.get("labels") or []],
                "comments": issue.get("comments"),
                "created_at": issue.get("created_at"),
            }
            for issue in issue_list
            if "pull_request" not in issue
        ],
        "style": style,
        "baseline": baseline,
        "notes": notes,
    }

    if not licence["permissive"]:
        ctx.write_stage_json("s0", "repo", repo_json)
        raise StopRun("s0", f"licence is {licence['spdx'] or 'not found'}, not one this tool may patch")
    if cla["required"]:
        ctx.write_stage_json("s0", "repo", repo_json)
        raise StopRun("s0", f"a {cla['kind'].upper()} is required: {cla['evidence'][:120]}")
    if not test_command["cmd"]:
        ctx.write_stage_json("s0", "repo", repo_json)
        raise StopRun("s0", "no test suite, so there is nothing to prove a defect against")

    output = ctx.write_stage_json("s0", "repo", repo_json)
    run.meta["pinned_sha"] = pinned
    run.save()
    checks = {
        "pinned_sha": pinned[:12],
        "licence": licence["spdx"],
        "test_command": test_command["cmd"],
        "test_command_confidence": test_command["confidence"],
        "baseline": baseline["status"],
        "baseline_command": baseline.get("command_run"),
        "baseline_counts": baseline.get("counts"),
        "files": stats["files"],
        "languages": list(languages)[:3],
    }
    return StageOutcome(status="done", outputs=[output], checks=checks)


def _early_stop(ctx: Context, info: dict, reason: str) -> None:
    """A run that stops before the clone still leaves what it learned on disk."""
    ctx.write_stage_json(
        "s0",
        "repo",
        {
            "repo": ctx.repo,
            "html_url": info.get("html_url"),
            "description": info.get("description"),
            "default_branch": info.get("default_branch"),
            "pinned_sha": None,
            "archived": bool(info.get("archived")),
            "fork": bool(info.get("fork")),
            "stars": info.get("stargazers_count"),
            "size_mb": round((info.get("size") or 0) / 1024, 1),
            "stopped": {"stage": "s0", "reason": reason},
        },
    )
    raise StopRun("s0", reason)


def _baseline(ctx: Context, clone_dir: Path, test_command: dict) -> dict:
    if not ctx.options.get("run_baseline"):
        return {
            "status": "skipped",
            "reason": (
                "local run: repository code is only executed in the CI job container "
                "(D5), so the baseline belongs to the runner"
            ),
        }
    if not test_command["cmd"]:
        return {"status": "unavailable", "reason": "no test command"}
    command, machine = testrunners.with_machine_output(test_command["cmd"])
    started = subprocess.run(
        command,
        cwd=str(clone_dir),
        shell=True,
        capture_output=True,
        text=True,
        timeout=BASELINE_TIMEOUT,
    )
    text = (started.stdout or "") + (started.stderr or "")
    ctx.write_stage_text("s0", "baseline.txt", text)
    runner = testrunners.runner_for(test_command["cmd"])
    parsed = testrunners.parse_events(text) if machine else testrunners.parse_pytest_summary(text)
    return {
        "status": "ran",
        "command_run": command,
        "runner": runner,
        "machine_readable": machine,
        "exit_code": started.returncode,
        "counts": parsed["counts"],
        "failed_tests": parsed["failed"],
        "suites": parsed["suites"][:20],
        "output": "stages/s0/baseline.txt",
    }


def _counts(text: str) -> dict:
    counts: dict[str, int] = {}
    for name, key in (("passed", "passed"), ("failed", "failed"), ("error", "error"),
                      ("errors", "error"), ("skipped", "skipped"), ("xfailed", "xfailed")):
        match = re.search(rf"(\d+) {name}\b", text)
        if match and key not in counts:
            counts[key] = int(match.group(1))
    return counts
