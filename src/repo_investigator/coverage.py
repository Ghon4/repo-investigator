"""The coverage bar a repository's own CI enforces, and the number its suite produces.

A pass/fail count says nothing about coverage. Repositories that gate on a
minimum will refuse a fix that passes every test but covers fewer lines than
before, so the run has to read the same number their gate reads.
"""

from __future__ import annotations

import base64
import re
import subprocess
from pathlib import Path

from .errors import InvestigatorError

MIN_COVERAGE = re.compile(r"--min-coverage[=\s]+(\d+)")
MIN_COVERAGE_INPUT = re.compile(r"min_coverage:[^\n]*\n(?:[^\n]*\n){0,6}?[^\n]*default:\s*(\d+)")
REPORT_ON = re.compile(r"--report-on[=\s]+\"?([\w./-]+)\"?")
REPORT_ON_INPUT = re.compile(r"report_on:[^\n]*\n(?:[^\n]*\n){0,6}?[^\n]*default:\s*\"?([\w./-]+)\"?")
USES = re.compile(r"uses:\s*([\w.-]+)/([\w.-]+)/\.github/workflows/([\w.-]+\.ya?ml)@(\S+)")


def minimum_in(text: str) -> int | None:
    """The coverage minimum this text states, if it states one."""
    for pattern in (MIN_COVERAGE, MIN_COVERAGE_INPUT):
        found = pattern.search(text or "")
        if found:
            return int(found.group(1))
    return None


def report_on_in(text: str) -> str | None:
    for pattern in (REPORT_ON, REPORT_ON_INPUT):
        found = pattern.search(text or "")
        if found:
            return found.group(1)
    return None


def find_gate(root: Path, client=None, owner: str = "", name: str = "") -> dict:
    """Where the repository's own CI sets a coverage minimum, and what it is.

    A workflow that calls a reusable workflow keeps the number in the called
    file, so that file is fetched once and read too.
    """
    gate = {"minimum": None, "report_on": None, "source": "", "command": ""}
    workflows = Path(root) / ".github" / "workflows"
    if not workflows.is_dir():
        return gate
    for path in sorted(workflows.glob("*.y*ml")):
        text = path.read_text(encoding="utf-8", errors="replace")
        found = minimum_in(text)
        if found is not None:
            gate.update(minimum=found, report_on=report_on_in(text),
                        source=str(path.relative_to(root)), command=_command_line(text, found))
            return gate
        for used_owner, used_name, used_path, ref in USES.findall(text):
            called = _reusable(client, used_owner, used_name, f".github/workflows/{used_path}", ref)
            found = minimum_in(called)
            if found is not None:
                gate.update(minimum=found, report_on=report_on_in(called),
                            source=f"{used_owner}/{used_name}/.github/workflows/{used_path}@{ref}",
                            command=_command_line(called, found))
                return gate
    return gate


def _reusable(client, owner: str, name: str, path: str, ref: str) -> str:
    if client is None or not owner or not name:
        return ""
    try:
        blob = client.get(f"/repos/{owner}/{name}/contents/{path}", {"ref": ref})
    except InvestigatorError:
        return ""
    try:
        return base64.b64decode((blob or {}).get("content") or "").decode("utf-8", "replace")
    except (ValueError, TypeError):
        return ""


def _command_line(text: str, minimum: int) -> str:
    for line in (text or "").splitlines():
        if "--min-coverage" in line:
            cleaned = " ".join(line.split())
            if "${{" in cleaned:
                return f"a coverage minimum of {minimum}"
            return cleaned
    return f"a coverage minimum of {minimum}"


def lcov_percent(text: str, report_on: str | None = None) -> dict:
    """Line coverage from an lcov report, optionally only for one directory."""
    lines_found = 0
    lines_hit = 0
    files = 0
    current = ""
    counts: dict[str, list[int]] = {}
    for line in (text or "").splitlines():
        if line.startswith("SF:"):
            current = line[3:].strip()
            counts.setdefault(current, [0, 0])
        elif line.startswith("LF:"):
            counts.setdefault(current, [0, 0])[0] = int(line[3:] or 0)
        elif line.startswith("LH:"):
            counts.setdefault(current, [0, 0])[1] = int(line[3:] or 0)
    for path, (found, hit) in counts.items():
        if report_on and f"/{report_on.strip('/')}/" not in f"/{path}" and not path.startswith(f"{report_on.strip('/')}/"):
            continue
        if not found:
            continue
        files += 1
        lines_found += found
        lines_hit += hit
    percent = round(100.0 * lines_hit / lines_found, 2) if lines_found else None
    return {"percent": percent, "lines_found": lines_found, "lines_hit": lines_hit, "files": files}


def measure(root: Path, command: str | None, gate: dict, *, execute: bool, timeout: int = 1800) -> dict:
    """Run the repository's suite with coverage and read the number its gate reads."""
    minimum = gate.get("minimum")
    if minimum is None:
        return {"status": "no_gate", "reason": "the repository's CI sets no coverage minimum"}
    if not execute:
        return {"status": "not_run", "reason": "coverage is measured in the CI job container only",
                "minimum": minimum, "source": gate.get("source")}
    report_on = gate.get("report_on") or "lib"
    argv = _coverage_argv(command, report_on)
    if argv is None:
        return {"status": "unavailable", "reason": "no coverage command for this test runner",
                "minimum": minimum, "source": gate.get("source")}
    try:
        completed = subprocess.run(argv, cwd=str(root), capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        return {"status": "unavailable", "reason": f"the coverage run did not finish: {exc}",
                "minimum": minimum, "source": gate.get("source")}
    if runner_of(command) == "dart" and not (Path(root) / "coverage" / "lcov.info").is_file():
        _format_dart_coverage(root, report_on)
    lcov = Path(root) / "coverage" / "lcov.info"
    if not lcov.is_file():
        tail = " ".join(((completed.stdout or "") + (completed.stderr or "")).split())[-300:]
        return {"status": "unavailable", "reason": f"no lcov report was written: {tail}",
                "minimum": minimum, "source": gate.get("source")}
    reading = lcov_percent(lcov.read_text(encoding="utf-8", errors="replace"), report_on)
    percent = reading["percent"]
    return {
        "status": "ran",
        "percent": percent,
        "minimum": minimum,
        "ok": percent is not None and percent + 1e-9 >= minimum,
        "report_on": report_on,
        "source": gate.get("source"),
        "lines": {"found": reading["lines_found"], "hit": reading["lines_hit"], "files": reading["files"]},
        "exit_code": completed.returncode,
    }


def runner_of(command: str | None) -> str:
    from .testrunners import runner_for

    return runner_for(command)


def _format_dart_coverage(root: Path, report_on: str) -> None:
    """dart test writes per-test json; the lcov report comes from the coverage package."""
    subprocess.run(
        [
            "dart", "run", "coverage:format_coverage", "--lcov",
            "--in=coverage", "--out=coverage/lcov.info",
            f"--report-on={report_on}",
            "--packages=.dart_tool/package_config.json",
        ],
        cwd=str(root), capture_output=True, text=True, timeout=600,
    )


def _coverage_argv(command: str | None, report_on: str) -> list[str] | None:
    runner = runner_of(command)
    if runner == "flutter":
        return ["flutter", "test", "--coverage", "--reporter=json"]
    if runner == "dart":
        return [
            "dart", "test", "--coverage=coverage", "--reporter=json",
        ]
    return None
