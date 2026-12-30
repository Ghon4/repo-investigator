"""Running a suite and reading its result without guessing from prose.

pytest prints a summary line. `dart test` and `flutter test` can print an event
stream instead: `dart test --reporter=json` and `flutter test --machine`. Those
events are what the red/green stages need, so the baseline asks for them.
"""

from __future__ import annotations

import json

MACHINE_FLAGS = {
    "dart test": "--reporter=json",
    "flutter test": "--machine",
}


def runner_for(command: str | None) -> str:
    command = (command or "").strip()
    if command.startswith("flutter test"):
        return "flutter"
    if command.startswith("dart test"):
        return "dart"
    if "pytest" in command:
        return "pytest"
    return "other"


def with_machine_output(command: str) -> tuple[str, bool]:
    """The command that also prints events, and whether it does."""
    command = (command or "").strip()
    for prefix, flag in MACHINE_FLAGS.items():
        if command == prefix:
            return f"{command} {flag}", True
        if command.startswith(prefix + " "):
            return f"{command} {flag}", True
    return command, False


def parse_events(text: str) -> dict:
    """Counts from a dart/flutter test event stream."""
    events: list[dict] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue

    names: dict[int, str] = {}
    suites: dict[int, str] = {}
    test_suite: dict[int, str] = {}
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    failed: list[dict] = []
    success: bool | None = None

    for event in events:
        kind = event.get("type")
        if kind == "suite":
            suite = event.get("suite") or {}
            suites[suite.get("id")] = suite.get("path") or ""
        elif kind == "testStart":
            test = event.get("test") or {}
            names[test.get("id")] = test.get("name") or ""
            test_suite[test.get("id")] = suites.get(test.get("suiteID"), "")
        elif kind == "error":
            test_id = event.get("testID")
            if test_id in names:
                failed.append({
                    "test": names[test_id],
                    "suite": test_suite.get(test_id, ""),
                    "error": str(event.get("error"))[:200],
                })
        elif kind == "testDone":
            if event.get("hidden"):
                continue
            if event.get("skipped"):
                counts["skipped"] += 1
                continue
            result = event.get("result")
            name = names.get(event.get("testID"), "")
            suite = test_suite.get(event.get("testID"), "")
            if result == "success":
                counts["passed"] += 1
            elif result == "failure":
                counts["failed"] += 1
                failed.append({"test": name, "suite": suite, "error": ""})
            else:
                counts["errors"] += 1
                failed.append({"test": name, "suite": suite, "error": str(result)})
        elif kind == "done":
            success = bool(event.get("success"))

    seen: set[str] = set()
    unique_failed = []
    for item in failed:
        key = item.get("test") or ""
        if key in seen:
            continue
        seen.add(key)
        unique_failed.append(item)
    return {
        "counts": counts,
        "failed": unique_failed[:20],
        "suites": sorted(path for path in suites.values() if path),
        "success": success,
        "events": len(events),
    }


def parse_pytest_summary(text: str) -> dict:
    import re

    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    failed = [
        {"test": match.group(1).strip(), "error": ""}
        for match in re.finditer(r"^FAILED\s+(\S+)", text or "", flags=re.MULTILINE)
    ]
    for word, key in (("passed", "passed"), ("failed", "failed"), ("skipped", "skipped"), ("error", "errors"), ("errors", "errors")):
        match = re.search(rf"(\d+) {word}\b", text or "")
        if match and not counts.get(key):
            counts[key] = int(match.group(1))
    return {"counts": counts, "failed": failed[:20], "suites": [], "success": None, "events": 0}
