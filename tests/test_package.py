import subprocess
from pathlib import Path

import pytest

from repo_investigator import packager
from repo_investigator.errors import StopRun
from repo_investigator.runlog import Run
from repo_investigator.stages import Context
from repo_investigator.stages import s7_package

DIFF = """--- a/lib/replay/runner.dart
+++ b/lib/replay/runner.dart
@@ -358,8 +358,9 @@ final class ReplayRunner {
         final authLines = auths.all.values
-            .where((a) => a.accountId == accountId)
+            .where((a) => a.accountId == accountId && a.bookingDay <= day)
             .map(auths.describe)
             .join('; ');
"""


def _candidate():
    return {
        "id": "fix-94bd0c4", "source": "contradiction",
        "title": "Restated per-day auth summary counts later bookings",
        "summary": "The restated table lists authorisations booked after the day being restated.",
        "where": ["lib/replay/runner.dart"], "symbols": [],
        "correct": "Each restated day lists only the authorisations booked by that day.",
        "proof": "p", "failing_test": "f", "est_lines": 3, "est_files": 1,
        "behaviour": "module-visible",
    }


def _git_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=str(root), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(root), check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=str(root), check=True)
    for subject in ("fix: restated table auths only as of each value day", "docs: worklog",
                    "fix: count a failing test once"):
        (root / "f.txt").write_text(subject, encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=str(root), check=True)
        subprocess.run(["git", "commit", "-qm", subject], cwd=str(root), check=True)
    return root


def test_the_repo_style_is_read_from_its_own_history(tmp_path: Path):
    style = packager.repo_style(_git_repo(tmp_path / "repo"))
    assert style["prefix"] == "fix"
    assert style["case"] == "lower"


def test_the_branch_and_the_subject_follow_the_style(tmp_path: Path):
    style = packager.repo_style(_git_repo(tmp_path / "repo"))
    package = {"title": "Restated per-day auth summary counts later bookings"}
    from repo_investigator.candidates import Candidate

    candidate = Candidate(**_candidate())
    assert packager.branch_name(candidate, style) == "fix/restated-per-day-auth-summary-counts"
    assert style["prefix"] == "fix"
    assert packager.subject_line(candidate, style) == "fix: restated per-day auth summary counts later bookings"


def _docs_heavy_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=str(root), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(root), check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=str(root), check=True)
    for subject in ("docs: worklog", "docs: numbers", "docs: rejected list", "docs: readme",
                    "feat: day close", "fix: count a failing test once"):
        (root / "f.txt").write_text(subject, encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=str(root), check=True)
        subprocess.run(["git", "commit", "-qm", subject], cwd=str(root), check=True)
    return root


def test_a_fix_in_source_code_is_a_fix_even_when_the_history_is_mostly_docs(tmp_path: Path):
    style = packager.style_for_change(_docs_heavy_repo(tmp_path / "repo"), DIFF)
    assert style["prefix"] == "fix"
    from repo_investigator.candidates import Candidate

    candidate = Candidate(**_candidate())
    assert packager.subject_line(candidate, style) == "fix: restated per-day auth summary counts later bookings"
    assert packager.branch_name(candidate, style) == "fix/restated-per-day-auth-summary-counts"


def test_a_documentation_only_change_is_docs(tmp_path: Path):
    diff = "--- a/docs/notes.md\n+++ b/docs/notes.md\n@@ -1 +1 @@\n-a\n+b\n"
    style = packager.style_for_change(_docs_heavy_repo(tmp_path / "repo"), diff)
    assert style["prefix"] == "docs"


def test_a_test_only_change_is_a_test(tmp_path: Path):
    diff = "--- a/test/x_test.dart\n+++ b/test/x_test.dart\n@@ -1 +1 @@\n-a\n+b\n"
    assert packager.change_kind(diff) == "test"


def test_a_workflow_change_is_ci(tmp_path: Path):
    diff = "--- a/.github/workflows/tests.yml\n+++ b/.github/workflows/tests.yml\n@@ -1 +1 @@\n-a\n+b\n"
    assert packager.change_kind(diff) == "ci"


def test_a_repository_without_prefixes_keeps_its_plain_subject(tmp_path: Path):
    root = tmp_path / "repo"
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=str(root), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(root), check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=str(root), check=True)
    for subject in ("Add the ledger", "Close the day", "Count a failing test once"):
        (root / "f.txt").write_text(subject, encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=str(root), check=True)
        subprocess.run(["git", "commit", "-qm", subject], cwd=str(root), check=True)
    style = packager.style_for_change(root, DIFF)
    assert style["prefix"] == ""
    from repo_investigator.candidates import Candidate

    assert packager.subject_line(Candidate(**_candidate()), style) == (
        "Restated per-day auth summary counts later bookings"
    )


def test_the_pr_body_carries_the_coverage_the_repository_gates_on():
    lines = packager._coverage_lines(
        {"status": "ran", "percent": 98.4, "minimum": 100, "report_on": "lib",
         "source": "VeryGoodOpenSource/very_good_workflows/.github/workflows/dart_package.yml@v2"}
    )
    assert lines == [
        "- coverage on the `lib` tree: 98.4% against the repository's own minimum of 100% "
        "(VeryGoodOpenSource/very_good_workflows/.github/workflows/dart_package.yml@v2)"
    ]
    assert packager._coverage_lines({"status": "no_gate"}) == []


def _finished_run(tmp_path: Path, *, comparison: str = "clean", red: str = "passed") -> Run:
    run = Run.create(tmp_path / "runs", "Ghon4/mal-ledger")
    run.write_json("stages/s0/repo.json", {"test_command": {"cmd": "dart test"}})
    run.write_json(
        "stages/s3/proof.json",
        {"repo": "Ghon4/mal-ledger", "pinned_sha": "55f85ddea981655de7235ea92107b3baf1ae7a00",
         "comparison": "94bd0c4e8948 fixed it", "verdict": "proven", "marker": "MAL_LEDGER_AUTH_SUMMARY_BUG",
         "script": "stages/s3/repro_fix_94bd0c4.dart",
         "pinned_run": {"exit_code": 255, "stdout": "", "stderr": "MAL_LEDGER_AUTH_SUMMARY_BUG\n"},
         "comparison_run": {"exit_code": 0, "stdout": "", "stderr": ""}},
    )
    run.write_json(
        "stages/s4/red.json",
        {"test_path": "test/replay_auth_summary_test.dart", "failed": 1, "errors": 0,
         "suite_before": {"status": "ran", "counts": {"passed": 27, "failed": 1, "errors": 0},
                          "failed": ["INTENTIONAL FAIL: Auth-B decision is path-dependent"]}},
    )
    run.write_text("stages/s5/diff.patch", DIFF)
    run.write_json(
        "stages/s5/fix.json",
        {"test_path": "test/replay_auth_summary_test.dart", "patch_files": ["lib/replay/runner.dart"],
         "cap": {"ok": True, "files": ["lib/replay/runner.dart"], "changed_lines": 2},
         "red_after": {"status": red}},
    )
    run.write_json(
        "stages/s6/green.json",
        {"red_test": {"status": red},
         "suite_after": {"status": "ran", "counts": {"passed": 28, "failed": 1, "errors": 0},
                         "failed": ["INTENTIONAL FAIL: Auth-B decision is path-dependent"]},
         "comparison": {"status": comparison, "new_failures": [],
                        "known_failures": ["INTENTIONAL FAIL: Auth-B decision is path-dependent"]},
         "cap": {"ok": True, "files": ["lib/replay/runner.dart"], "changed_lines": 2}},
    )
    _git_repo(run.work_dir / "repo")
    return run


def test_the_package_carries_the_branch_the_body_and_the_page(tmp_path: Path):
    run = _finished_run(tmp_path)
    ctx = Context(run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger",
                  model=None, options={"candidate": _candidate()})
    outcome = s7_package.run(ctx)
    assert outcome.status == "done", outcome.reason
    assert outcome.checks["sections"] == 4
    assert outcome.checks["branch"].startswith("fix/")
    assert outcome.checks["publish"] == "patch-only"
    body = (run.path / "stages/s7/pr-body.md").read_text(encoding="utf-8")
    for section in s7_package.SECTIONS:
        assert section in body
    assert "27 passed" in body and "28 passed" in body
    assert "MAL_LEDGER_AUTH_SUMMARY_BUG" in body
    page = (run.path / "stages/s7/case-file.md").read_text(encoding="utf-8")
    assert "## The reproduction" in page
    assert "exit code 255" in page and "exit code 0" in page
    assert "bookingDay <= day" in page
    assert "INTENTIONAL FAIL" in page


def test_a_run_that_is_not_clean_is_not_packaged(tmp_path: Path):
    run = _finished_run(tmp_path, comparison="blocked")
    ctx = Context(run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger",
                  model=None, options={"candidate": _candidate()})
    with pytest.raises(StopRun) as caught:
        s7_package.run(ctx)
    assert "not clean" in str(caught.value)


def test_a_red_test_that_never_passed_is_not_packaged(tmp_path: Path):
    run = _finished_run(tmp_path, red="not_run")
    ctx = Context(run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger",
                  model=None, options={"candidate": _candidate()})
    with pytest.raises(StopRun) as caught:
        s7_package.run(ctx)
    assert "not passing" in str(caught.value)


def test_publishing_without_a_client_keeps_the_patch(tmp_path: Path):
    run = _finished_run(tmp_path)
    ctx = Context(run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger",
                  model=None, options={"candidate": _candidate(), "publish": True})
    with pytest.raises(StopRun) as caught:
        s7_package.run(ctx)
    assert "GitHub client" in str(caught.value)
    assert (run.path / "stages/s7/pr-body.md").is_file()


def test_the_body_counts_the_red_run_where_the_stage_wrote_it(tmp_path: Path):
    run = _finished_run(tmp_path)
    run.write_json(
        "stages/s4/red.json",
        {"test_path": "test/replay_auth_summary_test.dart",
         "red": {"status": "red", "failed": 1, "errors": 0},
         "suite_before": {"status": "ran", "counts": {"passed": 27, "failed": 1, "errors": 0}, "failed": []}},
    )
    ctx = Context(run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger",
                  model=None, options={"candidate": _candidate()})
    outcome = s7_package.run(ctx)
    assert outcome.status == "done", outcome.reason
    body = (run.path / "stages/s7/pr-body.md").read_text(encoding="utf-8")
    assert "1 failed, 0 errors" in body
    assert "None failed" not in body
