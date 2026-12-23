import subprocess
from pathlib import Path

import pytest

from repo_investigator import fixer
from repo_investigator.errors import StopRun
from repo_investigator.runlog import Run
from repo_investigator.stages import Context
from repo_investigator.stages import s5_fix, s6_green

BEFORE = """final authLines = auths.all.values
    .where((a) => a.accountId == accountId)
    .map(auths.describe)
    .join('; ');
"""

AFTER = """final authLines = auths.all.values
    .where((a) => a.accountId == accountId && a.bookingDay <= day)
    .map(auths.describe)
    .join('; ');
"""

SMALL_PATCH = """--- a/lib/x.dart
+++ b/lib/x.dart
@@ -1,3 +1,3 @@
 int f() {
-  return 1;
+  return 2;
 }
"""


def _git_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=str(root), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(root), check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=str(root), check=True)
    (root / "lib").mkdir(exist_ok=True)
    (root / "lib" / "x.dart").write_text("int f() {\n  return 1;\n}\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(root), check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=str(root), check=True)
    return root


def test_a_fix_may_not_touch_the_failing_test():
    changes = {"test/x_test.dart": "void main() {}", "lib/x.dart": "int f() => 2;"}
    assert fixer.test_edits(changes, "test/x_test.dart") == ["test/x_test.dart"]
    assert fixer.test_edits({"lib/x.dart": "x"}, "test/x_test.dart") == []


def test_the_patch_is_written_before_anything_is_changed(tmp_path: Path):
    root = tmp_path / "repo"
    (root / "lib").mkdir(parents=True)
    (root / "lib" / "runner.dart").write_text(BEFORE, encoding="utf-8")
    patch = fixer.make_patch(root, {"lib/runner.dart": AFTER})
    assert "--- a/lib/runner.dart" in patch
    assert "+    .where((a) => a.accountId == accountId && a.bookingDay <= day)" in patch
    assert (root / "lib" / "runner.dart").read_text(encoding="utf-8") == BEFORE


def test_only_existing_allowed_files_are_written(tmp_path: Path):
    root = tmp_path / "repo"
    (root / "lib").mkdir(parents=True)
    (root / "lib" / "runner.dart").write_text(BEFORE, encoding="utf-8")
    touched = fixer.apply_changes(
        root,
        {"lib/runner.dart": AFTER, "lib/new.dart": "int g() => 1;", "lib/other.dart": "x"},
        allowed={"lib/runner.dart", "lib/new.dart"},
    )
    assert touched == ["lib/runner.dart"]
    assert (root / "lib" / "runner.dart").read_text(encoding="utf-8") == AFTER
    assert not (root / "lib" / "new.dart").exists()


def test_a_patch_applies_and_can_be_reverted(tmp_path: Path):
    root = _git_repo(tmp_path / "repo")
    result = fixer.apply_patch(root, SMALL_PATCH)
    assert result["ok"] is True, result["stderr"]
    assert "return 2" in (root / "lib" / "x.dart").read_text(encoding="utf-8")
    assert fixer.changed_lines(root) == {"files": ["lib/x.dart"], "changed_lines": 2}
    fixer.revert(root, ["lib/x.dart"])
    assert "return 1" in (root / "lib" / "x.dart").read_text(encoding="utf-8")
    assert fixer.changed_lines(root)["changed_lines"] == 0


def test_a_patch_that_does_not_fit_is_refused(tmp_path: Path):
    root = _git_repo(tmp_path / "repo")
    patch = SMALL_PATCH.replace("int f() {", "int g() {")
    result = fixer.apply_patch(root, patch)
    assert result["ok"] is False
    assert result["stderr"]


class FakeModel:
    def __init__(self, files: list[dict]):
        self.files = files

    def complete_json(self, stage, system, user, schema, max_repairs=1):
        payload = {"files": self.files, "rationale": "the summary must only list auths booked by that day"}
        return payload, type("R", (), {"usage": type("U", (), {"to_dict": lambda self: {}})()})


def _candidate_dict() -> dict:
    return {
        "id": "fix-94bd0c4", "source": "contradiction", "title": "auth summary counts future auths",
        "summary": "s", "where": ["lib/replay/runner.dart"], "symbols": [],
        "correct": "c", "proof": "p", "failing_test": "f", "est_lines": 3, "est_files": 1,
        "behaviour": "module-visible",
    }


def _run_with_red(tmp_path: Path) -> Run:
    run = Run.create(tmp_path / "runs", "Ghon4/mal-ledger")
    run.write_json(
        "stages/s0/repo.json",
        {"repo": "Ghon4/mal-ledger", "pinned_sha": "0" * 40,
         "test_command": {"cmd": "dart test"}, "baseline": {"status": "skipped"}},
    )
    run.write_text(
        "stages/s4/red-test.dart",
        "import 'package:test/test.dart';\nvoid main() {\n  test('x', () { expect(1, 1); });\n}\n",
    )
    run.write_json(
        "stages/s4/red.json",
        {"test_path": "test/replay_auth_summary_test.dart",
         "suite_before": {"status": "ran",
                          "counts": {"passed": 27, "failed": 1, "errors": 0},
                          "failed": ["test/intentional_test.dart::INTENTIONAL FAIL"]}},
    )
    repo = run.work_dir / "repo"
    (repo / "lib" / "replay").mkdir(parents=True)
    (repo / "lib" / "replay" / "runner.dart").write_text(BEFORE, encoding="utf-8")
    return run


def test_a_fix_that_edits_the_test_is_refused(tmp_path: Path):
    run = _run_with_red(tmp_path)
    ctx = Context(
        run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger",
        model=FakeModel([{"path": "test/replay_auth_summary_test.dart", "content": "void main() {}"}]),
        options={"candidate": _candidate_dict()},
    )
    with pytest.raises(StopRun) as caught:
        s5_fix.run(ctx)
    assert "tries to edit the test" in str(caught.value)


def test_a_fix_over_the_cap_is_refused_and_written_down(tmp_path: Path):
    run = _run_with_red(tmp_path)
    big = BEFORE + "".join(f"// filler line {n}\n" for n in range(45))
    ctx = Context(
        run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger",
        model=FakeModel([{"path": "lib/replay/runner.dart", "content": big}]),
        options={"candidate": _candidate_dict()},
    )
    with pytest.raises(StopRun) as caught:
        s5_fix.run(ctx)
    assert "outside the cap" in str(caught.value)
    assert (run.path / "stages/s5/fix-rejected.json").is_file()


def test_the_fix_is_written_as_a_patch_and_not_applied_here(tmp_path: Path):
    run = _run_with_red(tmp_path)
    ctx = Context(
        run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger",
        model=FakeModel([{"path": "lib/replay/runner.dart", "content": AFTER}]),
        options={"candidate": _candidate_dict()},
    )
    outcome = s5_fix.run(ctx)
    assert outcome.status == "stopped"
    assert "CI job container" in outcome.reason
    assert outcome.checks["cap_ok"] is True
    assert outcome.checks["changed_lines"] == 2
    assert outcome.checks["red_after"] == "not_run"
    patch = (run.path / "stages/s5/diff.patch").read_text(encoding="utf-8")
    assert "bookingDay <= day" in patch
    assert (run.work_dir / "repo" / "lib" / "replay" / "runner.dart").read_text(encoding="utf-8") == BEFORE


def test_a_supplied_patch_is_checked_against_the_cap_first(tmp_path: Path):
    run = _run_with_red(tmp_path)
    patch_file = tmp_path / "big.patch"
    patch_file.write_text(
        "--- a/lib/x.dart\n+++ b/lib/x.dart\n" + "".join(f"+line {n}\n" for n in range(45)),
        encoding="utf-8",
    )
    ctx = Context(
        run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger", model=None,
        options={"candidate": _candidate_dict(), "patch_file": str(patch_file)},
    )
    with pytest.raises(StopRun) as caught:
        s5_fix.run(ctx)
    assert "outside the cap" in str(caught.value)


def test_the_green_stage_stops_when_the_red_test_did_not_pass(tmp_path: Path):
    run = _run_with_red(tmp_path)
    run.write_json(
        "stages/s5/fix.json",
        {"candidate": "fix-94bd0c4", "test_path": "test/replay_auth_summary_test.dart",
         "patch_files": ["lib/replay/runner.dart"],
         "cap": {"ok": True, "files": ["lib/replay/runner.dart"], "changed_lines": 2},
         "red_after": {"status": "not_run",
                       "reason": "repository code is only executed in the CI job container"},
         "note": {}},
    )
    run.write_text("stages/s5/diff.patch", SMALL_PATCH)
    ctx = Context(run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger", model=None,
                  options={"candidate": _candidate_dict()})
    outcome = s6_green.run(ctx)
    assert outcome.status == "stopped"
    assert "not passing" in outcome.reason
    assert outcome.checks["red_test"] == "not_run"


def test_a_patch_that_does_not_apply_stops_the_run(tmp_path: Path):
    run = _run_with_red(tmp_path)
    patch_file = tmp_path / "stale.patch"
    patch_file.write_text(
        "--- a/lib/replay/runner.dart\n+++ b/lib/replay/runner.dart\n"
        "@@ -1,3 +1,3 @@\n- nothing like this line\n+ something else\n",
        encoding="utf-8",
    )
    ctx = Context(run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger", model=None,
                  options={"candidate": _candidate_dict(), "patch_file": str(patch_file), "execute": True})
    with pytest.raises(StopRun) as caught:
        s5_fix.run(ctx)
    assert "did not apply" in str(caught.value)
    assert (run.path / "stages/s5/fix-rejected.json").is_file()
