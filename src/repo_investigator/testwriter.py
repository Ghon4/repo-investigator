"""S4 Red: the reproduction rewritten as a test in the repository's own framework."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .testrunners import parse_events, parse_pytest_summary, runner_for

TEST_SCHEMA = {
    "type": "object",
    "required": ["path", "content", "test_name", "expectation"],
    "properties": {
        "path": {"type": "string", "minLength": 5},
        "content": {"type": "string", "minLength": 80},
        "test_name": {"type": "string", "minLength": 5},
        "expectation": {"type": "string", "minLength": 20},
    },
}

SYSTEM = (
    "You write one test in a repository's own test framework, at the repository's own path and "
    "in the style of the tests beside it. The test asserts the behaviour the candidate says is "
    "correct, so it fails on the code as it stands because of that behaviour and nothing else. "
    "No network, no sleeps, no fixtures that do not already exist, no changes to other files. "
    "Use only API the excerpts show. Give the repository-relative path the test belongs at."
)

FRAMEWORKS = {
    "dart": ("dart test", "test", "_test.dart"),
    "flutter": ("flutter test", "test", "_test.dart"),
    "pytest": ("pytest", "tests", "test_*.py"),
}


@dataclass
class RedResult:
    status: str
    reason: str
    failed: int = 0
    errors: int = 0
    failing_names: list[str] = None
    seconds: float = 0.0

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "reason": self.reason,
            "failed": self.failed,
            "errors": self.errors,
            "failing_names": self.failing_names or [],
            "seconds": round(self.seconds, 2),
        }


def expected_path_shape(command: str | None) -> tuple[str, str]:
    """The folder and suffix a test belongs at for this repo's runner."""
    runner = runner_for(command)
    return FRAMEWORKS.get(runner, ("pytest", "tests", "test_*.py"))[1:]


def build_test(model, candidate, static: dict, repo_json: dict, root: Path, repro: str) -> tuple[dict, dict]:
    folder, suffix = expected_path_shape((repo_json.get("test_command") or {}).get("cmd"))
    nearby = _nearby_tests(root, folder)
    user = (
        f"Repository: {repo_json.get('repo')}\n"
        f"Runner: {(repo_json.get('test_command') or {}).get('cmd')}\n"
        f"Tests live in {folder}/ and are named like {suffix}\n"
        f"Candidate: {candidate.title}\nWhat is wrong: {candidate.summary}\n"
        f"Correct behaviour: {candidate.correct}\nWhere: {', '.join(candidate.where)}\n\n"
        f"The reproduction that already shows it:\n{repro[:4000]}\n\n"
        f"Tests already in this repo, for style:\n{nearby}\n\n"
        "Write one test, in the same framework, that asserts the correct behaviour."
    )
    data, reply = model.complete_json("s4", SYSTEM, user, TEST_SCHEMA)
    return data, {"usage": reply.usage.to_dict()}


def guard_test(path: str, content: str, command: str | None) -> list[str]:
    problems: list[str] = []
    folder, suffix = expected_path_shape(command)
    if not path.startswith(folder.rstrip("/") + "/"):
        problems.append(f"the path is outside {folder}/")
    if suffix.startswith("_") and not path.endswith(suffix):
        problems.append(f"the name does not end with {suffix}")
    if suffix.startswith("test_") and not Path(path).name.startswith("test_"):
        problems.append(f"the name does not start with test_")
    if content.count("\n") > 200:
        problems.append("the test is over 200 lines")
    for needle in ("http://", "https://", "Future.delayed", "sleep(", "requests."):
        if needle in content:
            problems.append(f"the test uses {needle}")
    if not re.search(r"\b(expect|assert)\b", content):
        problems.append("the test asserts nothing")
    return problems


def place_test(root: Path, path: str, content: str) -> Path:
    target = Path(root) / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def python_argv(command: str, path: str) -> list[str]:
    """The repo's own pytest, so tests run where their dependencies live."""
    parts = (command or "").split()
    tail = ["-q", path] if path else ["-q"]
    if "pytest" in parts:
        head = parts[: parts.index("pytest")]
        return [*head, "pytest", *tail]
    return ["python", "-m", "pytest", *tail]


def run_one(root: Path, path: str, command: str, *, execute: bool, timeout: int = 300) -> RedResult:
    if not execute:
        return RedResult(
            status="not_run",
            reason="repository code is only executed in the CI job container (D5)",
        )
    runner = runner_for(command)
    if runner in ("dart", "flutter"):
        argv = ["dart" if runner == "dart" else "flutter", "test", "--reporter=json" if runner == "dart" else "--machine", path]
    else:
        argv = python_argv(command, path)
    import time

    env = dict(os.environ)
    # a runner started inside another project's environment would use the wrong python
    env.pop("VIRTUAL_ENV", None)
    started = time.monotonic()
    try:
        completed = subprocess.run(
            argv, cwd=str(root), capture_output=True, text=True, timeout=timeout, env=env
        )
    except subprocess.TimeoutExpired:
        return RedResult(status="wrong_reason", reason=f"the test did not finish in {timeout} seconds")
    seconds = time.monotonic() - started
    output = (completed.stdout or "") + (completed.stderr or "")
    parsed = parse_events(output) if runner in ("dart", "flutter") else parse_pytest_summary(output)
    counts = parsed["counts"]
    names = [item["test"] for item in parsed["failed"]]
    if (
        runner not in ("dart", "flutter")
        and completed.returncode != 0
        and not counts["failed"]
        and not counts["errors"]
        and not counts["passed"]
    ):
        tail = " ".join(output.split())[-300:]
        return RedResult(
            status="wrong_reason",
            reason=f"the test runner did not run the test: {tail}",
        )
    if counts["failed"] >= 1 and counts["errors"] == 0:
        return RedResult(
            status="red", reason="the test fails on an assertion about the wrong behaviour",
            failed=counts["failed"], errors=0, failing_names=names, seconds=seconds,
        )
    if counts["errors"] >= 1:
        return RedResult(
            status="wrong_reason", reason="the test errors instead of failing on an assertion",
            failed=counts["failed"], errors=counts["errors"], failing_names=names, seconds=seconds,
        )
    return RedResult(
        status="passed", reason="the test passes on the pinned commit",
        seconds=seconds,
    )


def suite_counts(root: Path, command: str | None, *, execute: bool, timeout: int = 900) -> dict:
    if not execute:
        return {"status": "not_run", "reason": "the suite runs in the CI job container only"}
    if not command:
        return {"status": "unavailable", "reason": "no test command"}
    runner = runner_for(command)
    if runner == "dart":
        argv = ["dart", "test", "--reporter=json"]
    elif runner == "flutter":
        argv = ["flutter", "test", "--machine"]
    else:
        argv = python_argv(command, "")
    import time

    env = dict(os.environ)
    env.pop("VIRTUAL_ENV", None)
    started = time.monotonic()
    try:
        completed = subprocess.run(
            argv, cwd=str(root), capture_output=True, text=True, timeout=timeout, env=env
        )
    except subprocess.TimeoutExpired:
        return {"status": "timeout"}
    output = (completed.stdout or "") + (completed.stderr or "")
    parsed = parse_events(output) if runner in ("dart", "flutter") else parse_pytest_summary(output)
    counts = parsed["counts"]
    if runner not in ("dart", "flutter") and not any(counts.values()) and completed.returncode != 0:
        return {
            "status": "unavailable",
            "reason": "the suite did not run: " + " ".join(output.split())[-300:],
        }
    return {
        "status": "ran",
        "counts": parsed["counts"],
        "failed": [item["test"] for item in parsed["failed"]],
        "seconds": round(time.monotonic() - started, 2),
        "exit_code": completed.returncode,
    }


def compare_suites(before: dict, after: dict) -> dict:
    """New failures block the change; failures that were already there do not."""
    if before.get("status") != "ran" or after.get("status") != "ran":
        return {
            "status": "unavailable",
            "reason": "one of the two suite runs did not happen",
            "new_failures": [],
            "known_failures": [],
        }
    before_counts = before.get("counts") or {}
    after_counts = after.get("counts") or {}
    known = list(before.get("failed") or [])
    now = list(after.get("failed") or [])
    new_failures = [name for name in now if name not in known]
    new_errors = int(after_counts.get("errors", 0)) - int(before_counts.get("errors", 0))
    return {
        "status": "blocked" if new_failures or new_errors > 0 else "clean",
        "new_failures": new_failures,
        "known_failures": known,
        "before": before_counts,
        "after": after_counts,
        "new_errors": max(0, new_errors),
    }


def _nearby_tests(root: Path, folder: str) -> str:
    chunks = []
    base = Path(root) / folder
    if not base.is_dir():
        return "none found"
    for path in sorted(base.rglob("*"))[:400]:
        if path.is_file() and path.suffix in (".dart", ".py"):
            text = path.read_text(encoding="utf-8", errors="replace")
            chunks.append(f"--- {path.relative_to(root)} ---\n" + "\n".join(text.splitlines()[:40]))
        if len(chunks) >= 2:
            break
    return "\n\n".join(chunks)[:6000] or "none found"
