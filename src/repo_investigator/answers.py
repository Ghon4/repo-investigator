"""Answers already recorded for a commit are reused instead of asked again (D11).

A run for a repository and commit that has been mapped before takes its model
answers from that earlier run's log, so the map a person approved does not
change under them. A commit with no recorded answers is called live.
"""

from __future__ import annotations

import json
from pathlib import Path

from .runlog import Run


def find_previous_run(root: Path, repo: str, sha: str, *, exclude: str | None = None) -> Run | None:
    """The newest finished run for this repository at this commit."""
    root = Path(root)
    if not root.is_dir():
        return None
    candidates: list[Run] = []
    for meta_path in sorted(root.glob("*/run.json")):
        if meta_path.parent.name.endswith("--replay"):
            continue
        if exclude and meta_path.parent.name == exclude:
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if meta.get("repo") != repo or meta.get("pinned_sha") != sha:
            continue
        if (meta.get("stages") or {}).get("s1", {}).get("status") != "done":
            continue
        if not (meta_path.parent / "stages/s1/model.json").exists():
            continue
        candidates.append(Run(meta_path.parent, meta))
    if not candidates:
        return None
    return sorted(candidates, key=lambda run: run.meta.get("created_at", ""))[-1]


def recorded_answers(run: Run) -> list[dict]:
    """The successful model calls of a run, in the order they were made."""
    return [call for call in run.model_calls() if call.get("ok", True)]


def describe(run: Run | None) -> dict:
    if run is None:
        return {"reused_from": None, "reason": "no earlier run for this commit"}
    return {"reused_from": run.id, "reason": "answers taken from that run's log"}
