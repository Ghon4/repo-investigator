"""S8 Learn: the case file, the run log, the metrics and the false-positive ledger.

Everything here is written to the repository, so a case file has a path a reader
can open rather than a promise.
"""

from __future__ import annotations

import json
from pathlib import Path

CASE_DIR = "case"
METRICS = "metrics.json"
LEDGER = "false-positives.md"
INDEX = "index.md"


def write_case(case_root: Path, run_id: str, page: str, log: dict) -> dict:
    """One folder per run: the page a reader opens, and the run it came from."""
    folder = Path(case_root) / run_id
    folder.mkdir(parents=True, exist_ok=True)
    page_path = folder / INDEX
    page_path.write_text(page, encoding="utf-8")
    log_path = folder / "run.json"
    log_path.write_text(json.dumps(log, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"folder": str(folder), "page": str(page_path), "log": str(log_path)}


def read_metrics(case_root: Path) -> dict:
    path = Path(case_root) / METRICS
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return {"runs": 0, "opened": 0, "merged": 0, "closed_invalid": 0}


def update_metrics(case_root: Path, *, opened: bool = False) -> dict:
    """Counted from the case folders, so running the same run twice changes nothing."""
    metrics = read_metrics(case_root)
    runs = 0
    opened_runs = 0
    for folder in sorted(Path(case_root).glob("*")):
        if not (folder / INDEX).is_file():
            continue
        runs += 1
        log = folder / "run.json"
        if log.is_file():
            try:
                data = json.loads(log.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                data = {}
            if (data.get("publish") or {}).get("pull_request"):
                opened_runs += 1
    metrics["runs"] = runs
    metrics["opened"] = max(int(metrics.get("opened", 0)), opened_runs)
    for key in ("opened", "merged", "closed_invalid"):
        metrics.setdefault(key, 0)
    path = Path(case_root) / METRICS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return metrics


def write_index(case_root: Path, entries: list[dict]) -> str:
    """The page that lists every run, newest first."""
    lines = ["# Case files", "", "One folder per run. Each page stands on its own.", ""]
    for entry in entries:
        lines.append(
            f"- [{entry['title']}]({entry['folder']}/index.md) — {entry['repo']} at "
            f"`{entry['sha'][:7]}`, {entry['outcome']}"
        )
    path = Path(case_root) / INDEX
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def read_index(case_root: Path) -> list[dict]:
    path = Path(case_root) / INDEX
    if not path.is_file():
        return []
    entries: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("- ["):
            continue
        try:
            title = line.split("[", 1)[1].split("]", 1)[0]
            folder = line.split("](", 1)[1].split("/index.md", 1)[0]
        except IndexError:
            continue
        rest = line.split("— ", 1)[-1]
        repo = rest.split(" at ", 1)[0].strip()
        sha = rest.split("`", 2)[1] if "`" in rest else ""
        outcome = rest.rsplit(", ", 1)[-1].strip()
        entries.append({"title": title, "folder": folder, "repo": repo, "sha": sha, "outcome": outcome})
    return entries


def record_false_positive(case_root: Path, *, repo: str, pull_request: str, reason: str) -> str:
    """A pull request closed as invalid goes in with its reason, and the filter learns from it."""
    path = Path(case_root) / LEDGER
    header = "# False positives\n\nEvery pull request closed as invalid, with the reason and the rule it adds.\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file():
        path.write_text(header + "\n", encoding="utf-8")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"\n## {repo} {pull_request}\n\n- closed as invalid: {reason}\n")
    return str(path)
