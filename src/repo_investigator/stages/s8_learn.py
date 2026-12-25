"""S8 Learn: write the case file, the run log, the metrics and the index."""

from __future__ import annotations

from pathlib import Path

from .. import learner
from ..errors import StopRun
from . import Context, StageOutcome


def run(ctx: Context) -> StageOutcome:
    package = ctx.stage_json("s7", "package")
    if not package:
        raise StopRun("s8", "there is no package to write a case file from")
    case_root = Path(ctx.options.get("case_dir") or learner.CASE_DIR)
    publish = ctx.stage_json("s7", "publish") or {}
    published = bool(package.get("published"))
    opened = bool(publish.get("pull_request"))

    written = learner.write_case(case_root, ctx.run.id, _page(ctx, package), _log(ctx, package))
    metrics = learner.update_metrics(case_root, opened=opened)
    entries = learner.read_index(case_root)
    entry = {
        "title": package.get("title") or ctx.repo,
        "folder": ctx.run.id,
        "repo": ctx.repo,
        "sha": package.get("pinned_sha") or "",
        "outcome": "pull request opened" if published or opened else "patch kept",
    }
    entries = [item for item in entries if item.get("folder") != ctx.run.id]
    index = learner.write_index(case_root, [entry, *entries])

    checks = {
        "case_file": written["page"],
        "run_log": written["log"],
        "index": index,
        "runs": metrics.get("runs"),
        "opened": metrics.get("opened"),
        "publish": "opened" if (published or opened) else "patch-only",
    }
    outputs = [written["page"], written["log"], index, str(case_root / learner.METRICS)]
    return StageOutcome(status="done", outputs=outputs, checks=checks)


def _page(ctx: Context, package: dict) -> str:
    """The case file is the package's own page, with where the run lives added."""
    from .. import packager

    page = packager.case_page(package)
    return page + "\n## The run\n\n- run folder: `" + ctx.run.id + "`\n"


def _log(ctx: Context, package: dict) -> dict:
    summary = ctx.run.read_json("run.json", {}) or {}
    return {
        "run": ctx.run.id,
        "publish": {"pull_request": (ctx.stage_json("s7", "publish") or {}).get("pull_request")},
        "repo": ctx.repo,
        "pinned_sha": package.get("pinned_sha"),
        "branch": package.get("branch"),
        "subject": package.get("subject"),
        "cap": package.get("cap"),
        "stages": {
            name: {"status": (stage or {}).get("status"), "checks": (stage or {}).get("checks")}
            for name, stage in (summary.get("stages") or {}).items()
        },
        "budget": summary.get("budget"),
        "model_calls": summary.get("model_calls"),
    }
