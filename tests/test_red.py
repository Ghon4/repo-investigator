from pathlib import Path

from repo_investigator import diffcap
from repo_investigator.candidates import Candidate
from repo_investigator.runlog import Run
from repo_investigator.stages import Context
from repo_investigator.stages import s4_red
from repo_investigator.testwriter import compare_suites, guard_test, run_one

PATCH_OK = """--- a/lib/x.dart
+++ b/lib/x.dart
@@ -1,3 +1,4 @@
 int f() {
-  return 1;
+  return 2;
 }
"""


def test_a_small_patch_is_inside_the_cap():
    result = diffcap.check(PATCH_OK)
    assert result["ok"] is True
    assert result["files"] == ["lib/x.dart"]
    assert result["changed_lines"] == 2


def test_a_patch_over_the_line_cap_is_refused():
    patch = "--- a/x.py\n+++ b/x.py\n" + "".join(f"+line {n}\n" for n in range(45))
    result = diffcap.check(patch)
    assert result["ok"] is False
    assert any("over the cap" in problem for problem in result["problems"])


def test_a_patch_over_the_file_cap_is_refused():
    patch = "".join(f"--- a/f{n}.py\n+++ b/f{n}.py\n+one\n" for n in range(4))
    result = diffcap.check(patch)
    assert result["ok"] is False
    assert any("files, over the cap" in problem for problem in result["problems"])


def test_an_empty_patch_is_refused():
    result = diffcap.check("")
    assert result["ok"] is False
    assert any("touches no file" in problem for problem in result["problems"])


def test_a_test_outside_the_test_folder_is_refused():
    problems = guard_test("lib/thing.dart", "void main() { expect(1, 1); }", "dart test")
    assert any("outside test/" in problem for problem in problems)


def test_a_test_that_asserts_nothing_is_refused():
    problems = guard_test("test/x_test.dart", "void main() { print('hi'); }", "dart test")
    assert any("asserts nothing" in problem for problem in problems)


def test_a_test_that_reaches_the_network_is_refused():
    problems = guard_test(
        "test/x_test.dart", "void main() { expect(1, 1); print('https://x'); }", "dart test"
    )
    assert any("uses https://" in problem for problem in problems)


def test_a_python_test_has_to_be_named_test_something():
    problems = guard_test("tests/thing.py", "def test_x():\n    assert 1\n", "uv run pytest")
    assert any("does not start with test_" in problem for problem in problems)


def test_a_clean_dart_test_passes_the_guard():
    content = "import 'package:test/test.dart';\nvoid main() {\n  test('x', () { expect(1, 1); });\n}\n"
    assert guard_test("test/x_test.dart", content, "dart test") == []


def test_a_new_failure_blocks():
    before = {"status": "ran", "counts": {"passed": 10, "failed": 0, "errors": 0}, "failed": []}
    after = {"status": "ran", "counts": {"passed": 10, "failed": 1, "errors": 0}, "failed": ["test/x_test.dart::x"]}
    result = compare_suites(before, after)
    assert result["status"] == "blocked"
    assert result["new_failures"] == ["test/x_test.dart::x"]


def test_a_failure_that_was_already_there_is_not_blamed():
    before = {"status": "ran", "counts": {"passed": 9, "failed": 1}, "failed": ["test/old_test.dart::old"]}
    after = {"status": "ran", "counts": {"passed": 9, "failed": 1}, "failed": ["test/old_test.dart::old"]}
    result = compare_suites(before, after)
    assert result["status"] == "clean"
    assert result["new_failures"] == []


def test_a_suite_comparison_without_two_runs_says_so():
    result = compare_suites({"status": "not_run"}, {"status": "ran", "counts": {}, "failed": []})
    assert result["status"] == "unavailable"


def test_running_a_test_without_execution_is_refused(tmp_path: Path):
    result = run_one(tmp_path, "test/x_test.dart", "dart test", execute=False)
    assert result.status == "not_run"
    assert "CI job container" in result.reason


class FakeModel:
    def complete_json(self, stage, system, user, schema, max_repairs=1):
        payload = {
            "path": "test/replay_auth_test.dart",
            "content": "import 'package:test/test.dart';\nvoid main() {\n  test('x', () { expect(1, 1); });\n}\n",
            "test_name": "auth summary",
            "expectation": "the summary lists only authorisations booked by then",
        }
        return payload, type("R", (), {"usage": type("U", (), {"to_dict": lambda self: {}})()})()


def test_the_stage_writes_the_test_and_stops_before_running_it(tmp_path: Path):
    run = Run.create(tmp_path / "runs", "Ghon4/mal-ledger")
    run.meta["pinned_sha"] = "0" * 40
    run.write_json("stages/s0/repo.json", {"repo": "Ghon4/mal-ledger", "pinned_sha": "0" * 40,
                                           "test_command": {"cmd": "dart test"}, "baseline": {"status": "skipped"}})
    (run.work_dir / "repo").mkdir(parents=True)
    ctx = Context(run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger", model=FakeModel(),
                  options={"candidate": _candidate_dict()})
    outcome = s4_red.run(ctx)
    assert outcome.status == "stopped"
    assert "CI job container" in outcome.reason
    written = run.path / "work/repo/test/replay_auth_test.dart"
    assert written.is_file()
    assert (run.path / "stages/s4/red.json").is_file()


def _candidate_dict() -> dict:
    return {
        "id": "fix-94bd0c4", "source": "contradiction", "title": "auth summary counts future auths",
        "summary": "s", "where": ["lib/replay/runner.dart"], "symbols": [],
        "correct": "c", "proof": "p", "failing_test": "f", "est_lines": 3, "est_files": 1,
        "behaviour": "module-visible",
    }
