"""The run folder: state, stage outputs, the model call log, and resume."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import __version__
from .budget import Budget

STAGE_ORDER = ["s0", "s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8"]

STAGE_STATUSES = {"pending", "done", "stopped", "failed", "skipped"}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def new_run_id(repo: str, when: time.struct_time | None = None) -> str:
    stamp = time.strftime("%Y%m%dT%H%M%S", when or time.gmtime())
    return f"{slug(repo.replace('/', '--'))}--{stamp}"


class Run:
    """One folder per run. Everything a run decided is readable from it."""

    def __init__(self, path: Path, meta: dict) -> None:
        self.path = Path(path)
        self.meta = meta

    # -- creation and loading -------------------------------------------------

    @classmethod
    def create(
        cls,
        root: Path,
        repo: str,
        *,
        budget: Budget | None = None,
        model_label: str = "none",
        run_id: str | None = None,
    ) -> "Run":
        root = Path(root)
        run_id = run_id or new_run_id(repo)
        path = root / run_id
        if path.exists():
            raise FileExistsError(f"run folder already exists: {path}")
        path.mkdir(parents=True)
        (path / "stages").mkdir()
        meta = {
            "id": run_id,
            "tool_version": __version__,
            "repo": repo,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "pinned_sha": None,
            "model": {"label": model_label},
            "budget": (budget or Budget()).to_dict(),
            "stages": {name: {"status": "pending"} for name in STAGE_ORDER},
            "outcome": {"status": "running", "reason": None},
            "notes": [],
        }
        run = cls(path, meta)
        run.save()
        return run

    @classmethod
    def load(cls, root: Path, run_id: str) -> "Run":
        path = Path(root) / run_id
        meta_path = path / "run.json"
        if not meta_path.exists():
            raise FileNotFoundError(f"no run.json in {path}")
        return cls(path, json.loads(meta_path.read_text(encoding="utf-8")))

    def save(self) -> None:
        self.write_json("run.json", self.meta)

    # -- paths ----------------------------------------------------------------

    @property
    def id(self) -> str:
        return self.meta["id"]

    def stage_dir(self, stage: str) -> Path:
        path = self.path / "stages" / stage
        path.mkdir(parents=True, exist_ok=True)
        return path

    def path_for(self, rel: str) -> Path:
        path = self.path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def work_dir(self) -> Path:
        path = self.path / "work"
        path.mkdir(exist_ok=True)
        return path

    # -- reading and writing --------------------------------------------------

    def write_json(self, rel: str, obj) -> Path:
        path = self.path_for(rel)
        path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return path

    def write_text(self, rel: str, text: str) -> Path:
        path = self.path_for(rel)
        path.write_text(text, encoding="utf-8")
        return path

    def read_json(self, rel: str, default=None):
        path = self.path / rel
        if not path.exists():
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    def log(self, message: str) -> None:
        line = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {message}\n"
        with (self.path / "log.txt").open("a", encoding="utf-8") as handle:
            handle.write(line)

    # -- model calls ----------------------------------------------------------

    def record_model_call(self, entry: dict) -> None:
        with (self.path / "model_calls.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def model_calls(self) -> list[dict]:
        path = self.path / "model_calls.jsonl"
        if not path.exists():
            return []
        entries = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                entries.append(json.loads(line))
        return entries

    # -- stage state ----------------------------------------------------------

    def mark_stage(
        self,
        stage: str,
        status: str,
        *,
        reason: str | None = None,
        outputs: list[str] | None = None,
        checks: dict | None = None,
    ) -> None:
        if status not in STAGE_STATUSES:
            raise ValueError(f"unknown stage status: {status}")
        record = self.meta["stages"].setdefault(stage, {})
        record["status"] = status
        record["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        if reason:
            record["reason"] = reason
        if outputs:
            record["outputs"] = outputs
        if checks is not None:
            record["checks"] = checks
        self.save()

    def stage_status(self, stage: str) -> str:
        return (self.meta["stages"].get(stage) or {}).get("status", "pending")

    def is_done(self, stage: str) -> bool:
        return self.stage_status(stage) == "done"

    def set_outcome(self, status: str, reason: str | None = None) -> None:
        self.meta["outcome"] = {"status": status, "reason": reason}
        self.save()

    def note(self, message: str) -> None:
        self.meta.setdefault("notes", []).append(message)
        self.save()

    def sync_budget(self, budget: Budget) -> None:
        self.meta["budget"] = budget.to_dict()
        self.save()

    @property
    def budget(self) -> Budget:
        return Budget.from_dict(self.meta.get("budget"))
