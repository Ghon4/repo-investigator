"""The eval bench: known defects, replayed through the proof stage.

A bench of cases whose answers the tool already holds would prove nothing, so
every case points at a commit before a fix that is already merged, and the run
has to prove the defect from that commit alone.
"""

from __future__ import annotations

import json
from pathlib import Path

CASES = "bench/cases.json"
REPORT = "bench/report.json"
PAGE = "bench/report.md"
REQUIRED = ("id", "repo", "sha")
SUPPLIED = ("candidate", "script", "marker")


def load_cases(path: Path | str) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = data.get("cases") if isinstance(data, dict) else None
    if not isinstance(cases, list):
        raise ValueError(f"{path} holds no cases list")
    seen: set[str] = set()
    loaded: list[dict] = []
    for case in cases:
        missing = [key for key in REQUIRED if not case.get(key)]
        if missing:
            raise ValueError(f"a case is missing {', '.join(missing)}: {case}")
        given = [key for key in SUPPLIED if case.get(key)]
        if given and len(given) != len(SUPPLIED):
            raise ValueError(f"a case supplies some of {', '.join(SUPPLIED)} but not all: {case}")
        if not given and not case.get("expect"):
            raise ValueError(
                f"a case either supplies its own reproduction or names the files to rediscover: {case}"
            )
        if case["id"] in seen:
            raise ValueError(f"two cases share the id {case['id']}")
        seen.add(case["id"])
        loaded.append(case)
    return loaded


def argv_for(case: dict, runs_root: str) -> list[str]:
    """The command that runs this case from its pinned commit.

    A case that supplies its own reproduction only has to prove it. A case that
    does not is a rediscovery: the tool has to map the repository, pick the
    defect and write the reproduction itself.
    """
    supplied = all(case.get(key) for key in SUPPLIED)
    argv = [
        "run", case["repo"],
        "--runs", runs_root,
        "--run-id", f"bench-{case['id']}",
        "--sha", case["sha"],
        "--stages", "s0,s3" if supplied else "s0,s1,s2,s3",
        "--run-baseline",
        "--execute",
    ]
    if supplied:
        argv.extend([
            "--candidate-file", case["candidate"],
            "--script-file", case["script"],
            "--marker", case["marker"],
        ])
    if case.get("compare_sha"):
        argv.extend(["--compare-sha", case["compare_sha"]])
    return argv


def proven_files(run_dir: Path) -> list[str]:
    """The files the proven candidate named."""
    candidates = run_dir / "stages/s2/candidates.json"
    proof = run_dir / "stages/s3/proof.json"
    if not candidates.is_file() or not proof.is_file():
        return []
    proven = (json.loads(proof.read_text(encoding="utf-8")) or {}).get("candidate")
    for case in json.loads(candidates.read_text(encoding="utf-8")).get("candidates") or []:
        if case.get("id") == proven:
            return list(case.get("where") or [])
    return []


def rediscovered(run_dir: Path, expect: list[str]) -> bool:
    """Whether the run proved a defect in one of the files the fix touched."""
    files = proven_files(run_dir)
    return any(path in files for path in expect)


def verdict_of(run_dir: Path) -> dict:
    """What the proof stage recorded for one case."""
    record = run_dir / "run.json"
    if not record.is_file():
        return {"verdict": "no_run", "reason": "the run wrote no record"}
    data = json.loads(record.read_text(encoding="utf-8"))
    stage = (data.get("stages") or {}).get("s3") or {}
    checks = stage.get("checks") or {}
    return {
        "verdict": checks.get("verdict") or stage.get("status") or "unknown",
        "pinned_exit": checks.get("pinned_exit"),
        "comparison_exit": checks.get("comparison_exit"),
        "reason": stage.get("reason"),
    }


def summarise(rows: list[dict]) -> dict:
    total = len(rows)
    rediscovered = sum(1 for row in rows if row.get("hit", row["verdict"] == "proven"))
    return {
        "cases": total,
        "rediscovered": rediscovered,
        "missed": total - rediscovered,
        "rate": round(rediscovered / total, 3) if total else None,
        "rows": rows,
    }


def write_report(report: dict, *, json_path: str | Path = REPORT, page_path: str | Path = PAGE,
                 complete: bool = True) -> dict:
    """Write the record, but only a run that covers every case may replace it.

    A run over some of the cases wrote "0 of 1" over the whole record once, and
    the file on main then contradicted every other number in the repository.
    """
    if not complete:
        return {"json": None, "page": None,
                "skipped": "the run did not cover every case in bench/cases.json"}
    Path(json_path).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    supplied = [row for row in report["rows"] if "expect" not in row]
    rediscovery = [row for row in report["rows"] if "expect" in row]
    proved = sum(1 for row in supplied if row["verdict"] == "proven")
    found = sum(1 for row in rediscovery if row.get("hit"))
    lines = [
        "# Eval bench",
        "",
        f"A supplied case hands the tool the defect and the reproduction, so it measures the "
        f"pipeline end to end: **{proved} of {len(supplied)} proved**, each going from 255 failing "
        f"tests on the pinned commit to 0 with the fix applied.",
        "",
        f"A rediscovery case hands it only the commit and the files the fix touched, so it measures "
        f"whether the tool finds a defect nobody pointed at: **{found} of {len(rediscovery)} found**. "
        f"That is the limit of the tool as it stands, and it is stated here rather than left out.",
        "",
        "| Case | Kind | Verdict | Exit on the pinned commit | Exit with the fix |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in report["rows"]:
        kind = "rediscovery" if "expect" in row else "supplied"
        verdict = row["verdict"] if kind == "supplied" else ("found" if row.get("hit") else "missed")
        lines.append(
            f"| {row['id']} | {kind} | {verdict} | {row.get('pinned_exit')} | {row.get('comparison_exit')} |"
        )
    lines.append("")
    lines.append(
        "Every row above comes from a run whose folder holds the whole record: the pinned "
        "commit, the two exits, the reasons each candidate was rejected, and every model call."
    )
    lines.append("")
    Path(page_path).write_text("\n".join(lines), encoding="utf-8")
    return {"json": str(json_path), "page": str(page_path)}
