import json
from pathlib import Path

import pytest

from repo_investigator import learner
from repo_investigator.errors import StopRun
from repo_investigator.stages import Context
from repo_investigator.stages import s8_learn


def _package(**extra) -> dict:
    data = {
        "repo": "Ghon4/mal-ledger",
        "title": "Day 6 interest reports the capitalisation credit",
        "pinned_sha": "1ca271b4c196b22306858c5cbd6f909dc3c057a9",
        "compare_sha": "eff6d2354b43",
        "branch": "fix/day6-observational-interest",
        "subject": "fix: replay Day 6 observational interest",
        "what_is_wrong": "w",
        "what_changed": "c",
        "diff": "--- a/lib/x.dart\n+++ b/lib/x.dart\n",
        "proof": {"marker": "M", "before": {"exit_code": 255, "output": "M"},
                  "after": {"exit_code": 0, "output": ""}},
        "repro_path": "stages/s3/repro.dart",
        "red": {"test_path": "test/x_test.dart", "failed": 1, "errors": 0,
                "suite_before": {"counts": {"passed": 27, "failed": 1, "errors": 0}}},
        "green": {"suite_after": {"counts": {"passed": 28, "failed": 1, "errors": 0}},
                  "comparison": {"known_failures": ["INTENTIONAL FAIL"]},
                  "cap": {"ok": True, "files": ["lib/x.dart"], "changed_lines": 4}},
        "cap": {"ok": True, "files": ["lib/x.dart"], "changed_lines": 4},
        "test_command": "dart test",
        "case_path": "case/x/index.md",
        "published": False,
    }
    data.update(extra)
    return data


def test_a_case_file_lands_at_a_path_a_reader_can_open(tmp_path: Path):
    case_root = tmp_path / "case"
    written = learner.write_case(case_root, "run-1", "# page\n", {"run": "run-1"})
    assert Path(written["page"]).read_text(encoding="utf-8") == "# page\n"
    assert json.loads(Path(written["log"]).read_text(encoding="utf-8"))["run"] == "run-1"
    assert Path(written["page"]).parent.name == "run-1"


def test_metrics_count_the_case_files_and_the_pull_requests_they_hold(tmp_path: Path):
    case_root = tmp_path / "case"
    learner.write_case(case_root, "run-1", "# one\n", {"run": "run-1"})
    learner.write_case(case_root, "run-2", "# two\n", {"run": "run-2", "publish": {"pull_request": "https://x/1"}})
    metrics = learner.update_metrics(case_root)
    assert metrics["runs"] == 2
    assert metrics["opened"] == 1
    assert (case_root / learner.METRICS).is_file()


def test_the_index_lists_the_newest_run_first_and_can_be_read_back(tmp_path: Path):
    case_root = tmp_path / "case"
    learner.write_index(case_root, [
        {"title": "second", "folder": "run-2", "repo": "Ghon4/b", "sha": "b" * 40, "outcome": "patch kept"},
        {"title": "first", "folder": "run-1", "repo": "Ghon4/a", "sha": "a" * 40, "outcome": "pull request opened"},
    ])
    entries = learner.read_index(case_root)
    assert [e["title"] for e in entries] == ["second", "first"]
    assert entries[1]["outcome"] == "pull request opened"


def test_a_false_positive_is_recorded_with_its_reason(tmp_path: Path):
    path = learner.record_false_positive(tmp_path / "case", repo="Ghon4/x", pull_request="#4", reason="not a bug")
    text = Path(path).read_text(encoding="utf-8")
    assert "#4" in text and "not a bug" in text


def test_the_stage_writes_the_case_file_the_log_and_the_metrics(tmp_path: Path):
    from test_package import _finished_run

    run = _finished_run(tmp_path)
    run.write_json("stages/s7/package.json", _package())
    ctx = Context(run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger",
                  model=None, options={"case_dir": str(tmp_path / "case")})
    outcome = s8_learn.run(ctx)
    assert outcome.status == "done", outcome.reason
    page = Path(outcome.checks["case_file"])
    assert page.is_file()
    text = page.read_text(encoding="utf-8")
    assert "## The defect" in text
    assert "## The run" in text
    metrics = json.loads((tmp_path / "case" / learner.METRICS).read_text(encoding="utf-8"))
    assert metrics["runs"] == 1
    assert metrics["opened"] == 0


def test_a_run_without_a_package_has_no_case_file(tmp_path: Path):
    from test_package import _finished_run

    run = _finished_run(tmp_path)
    ctx = Context(run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger",
                  model=None, options={"case_dir": str(tmp_path / "case")})
    with pytest.raises(StopRun) as caught:
        s8_learn.run(ctx)
    assert "no package" in str(caught.value)


def test_running_the_same_case_twice_does_not_change_the_metrics(tmp_path: Path):
    case_root = tmp_path / "case"
    learner.write_case(case_root, "run-1", "# one\n", {"run": "run-1"})
    first = learner.update_metrics(case_root)
    learner.write_case(case_root, "run-1", "# one\n", {"run": "run-1"})
    second = learner.update_metrics(case_root)
    assert first == second
    assert second["runs"] == 1
