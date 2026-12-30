import json
from pathlib import Path

from repo_investigator import testrunners

FIXTURE = Path(__file__).parent / "fixtures" / "dart_test_json.jsonl"


def test_dart_and_flutter_get_their_own_machine_flag():
    assert testrunners.with_machine_output("dart test") == ("dart test --reporter=json", True)
    assert testrunners.with_machine_output("flutter test") == ("flutter test --machine", True)
    assert testrunners.with_machine_output("uv run pytest") == ("uv run pytest", False)
    assert testrunners.with_machine_output("make test") == ("make test", False)


def test_the_runner_is_named_from_the_command():
    assert testrunners.runner_for("dart test") == "dart"
    assert testrunners.runner_for("flutter test") == "flutter"
    assert testrunners.runner_for("uv run pytest") == "pytest"
    assert testrunners.runner_for(None) == "other"


def test_a_real_dart_event_stream_is_counted():
    parsed = testrunners.parse_events(FIXTURE.read_text(encoding="utf-8"))
    assert parsed["counts"] == {"passed": 1, "failed": 1, "skipped": 1, "errors": 0}
    assert parsed["suites"] == ["test/dartfx_test.dart"]
    assert parsed["success"] is False
    failed = {item["test"] for item in parsed["failed"]}
    assert failed == {"fails on purpose"}


def test_a_failing_test_is_reported_once():
    events = [
        {"type": "testStart", "test": {"id": 3, "name": "one test", "suiteID": 0}},
        {"type": "error", "testID": 3, "error": "Expected: <5>"},
        {"type": "testDone", "testID": 3, "result": "failure", "hidden": False},
        {"type": "done", "success": False},
    ]
    parsed = testrunners.parse_events("\n".join(json.dumps(event) for event in events))
    assert [item["test"] for item in parsed["failed"]] == ["one test"]
    assert parsed["counts"]["failed"] == 1


def test_hidden_load_tests_are_not_counted():
    events = [
        {"type": "suite", "suite": {"id": 0, "path": "test/a_test.dart"}},
        {"type": "testStart", "test": {"id": 1, "name": "loading", "suiteID": 0}},
        {"type": "testDone", "testID": 1, "result": "success", "hidden": True},
        {"type": "testStart", "test": {"id": 2, "name": "real", "suiteID": 0}},
        {"type": "testDone", "testID": 2, "result": "success", "hidden": False},
        {"type": "done", "success": True},
    ]
    parsed = testrunners.parse_events("\n".join(json.dumps(event) for event in events))
    assert parsed["counts"]["passed"] == 1
    assert parsed["success"] is True


def test_a_pytest_summary_is_read():
    parsed = testrunners.parse_pytest_summary("48 passed, 2 skipped in 1.20s")
    assert parsed["counts"]["passed"] == 48
    assert parsed["counts"]["skipped"] == 2


def test_a_failing_test_keeps_the_file_it_came_from():
    from repo_investigator.testrunners import parse_events

    stream = "\n".join([
        '{"type":"suite","suite":{"id":1,"path":"test/a_test.dart"}}',
        '{"type":"testStart","test":{"id":2,"name":"a fails","suiteID":1}}',
        '{"type":"error","testID":2,"error":"boom"}',
        '{"type":"testDone","testID":2,"result":"failure","hidden":false,"skipped":false}',
        '{"type":"done","success":false}',
    ])
    parsed = parse_events(stream)
    assert parsed["failed"][0]["suite"] == "test/a_test.dart"
    assert parsed["failed"][0]["test"] == "a fails"
