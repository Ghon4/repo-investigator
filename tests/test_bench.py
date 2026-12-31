import json
from pathlib import Path

import pytest

from repo_investigator import bench


def test_every_case_needs_the_fields_the_proof_needs(tmp_path: Path):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": [{"id": "a", "repo": "o/r"}]}), encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        bench.load_cases(path)
    assert "missing" in str(caught.value)


def test_two_cases_cannot_share_an_id(tmp_path: Path):
    case = {"id": "a", "repo": "o/r", "sha": "1", "candidate": "c", "script": "s", "marker": "m"}
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": [case, case]}), encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        bench.load_cases(path)
    assert "share the id" in str(caught.value)


def test_the_command_pins_the_commit_and_proves_only(tmp_path: Path):
    case = {"id": "a", "repo": "o/r", "sha": "abc", "compare_sha": "def",
            "candidate": "c.json", "script": "s.dart", "marker": "M"}
    argv = bench.argv_for(case, "runs/bench")
    assert argv[:3] == ["run", "o/r", "--runs"]
    assert "--sha" in argv and argv[argv.index("--sha") + 1] == "abc"
    assert argv[argv.index("--stages") + 1] == "s0,s3"
    assert "--compare-sha" in argv and argv[argv.index("--compare-sha") + 1] == "def"
    assert "--execute" in argv


def test_a_case_without_a_fix_commit_compares_against_the_release(tmp_path: Path):
    case = {"id": "a", "repo": "o/r", "sha": "abc", "candidate": "c.json", "script": "s.dart", "marker": "M"}
    assert "--compare-sha" not in bench.argv_for(case, "runs")


def test_the_rate_counts_what_the_proof_stage_says(tmp_path: Path):
    run = tmp_path / "bench-a"
    run.mkdir()
    (run / "run.json").write_text(
        json.dumps({"stages": {"s3": {"status": "done", "checks": {"verdict": "proven",
                                                                   "pinned_exit": 255,
                                                                   "comparison_exit": 0}}}}),
        encoding="utf-8",
    )
    empty = tmp_path / "bench-b"
    empty.mkdir()
    (empty / "run.json").write_text(json.dumps({"stages": {"s3": {"status": "stopped",
                                                                 "reason": "no reproducer"}}}),
                                    encoding="utf-8")
    rows = [
        {"id": "a", **bench.verdict_of(run)},
        {"id": "b", **bench.verdict_of(empty)},
        {"id": "c", **bench.verdict_of(tmp_path / "missing")},
    ]
    report = bench.summarise(rows)
    assert report["cases"] == 3
    assert report["rediscovered"] == 1
    assert report["rate"] == 0.333


def test_the_report_is_written_as_a_page_and_a_record(tmp_path: Path):
    report = bench.summarise([{"id": "a", "verdict": "proven", "pinned_exit": 255, "comparison_exit": 0}])
    written = bench.write_report(report, json_path=tmp_path / "r.json", page_path=tmp_path / "r.md")
    assert Path(written["page"]).read_text(encoding="utf-8").startswith("# Eval bench")
    assert json.loads(Path(written["json"]).read_text())["rediscovered"] == 1


def test_a_case_without_a_reproduction_has_to_rediscover_it(tmp_path: Path):
    case = {"id": "r", "repo": "o/r", "sha": "abc", "expect": ["lib/a.dart"]}
    argv = bench.argv_for(case, "runs")
    assert argv[argv.index("--stages") + 1] == "s0,s1,s2,s3"
    assert "--candidate-file" not in argv


def test_a_case_is_only_a_hit_when_the_proven_defect_is_in_the_files_the_fix_touched(tmp_path: Path):
    run = tmp_path / "bench-r"
    (run / "stages/s2").mkdir(parents=True)
    (run / "stages/s3").mkdir(parents=True)
    (run / "stages/s2/candidates.json").write_text(
        json.dumps({"candidates": [{"id": "contradiction-1", "where": ["lib/other.dart"]}]}), encoding="utf-8"
    )
    (run / "stages/s3/proof.json").write_text(
        json.dumps({"candidate": "contradiction-1", "verdict": "proven"}), encoding="utf-8"
    )
    assert bench.proven_files(run) == ["lib/other.dart"]
    assert bench.rediscovered(run, ["lib/a.dart"]) is False
    assert bench.rediscovered(run, ["lib/other.dart"]) is True


def test_a_case_that_names_no_files_and_supplies_nothing_is_refused(tmp_path: Path):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": [{"id": "a", "repo": "o/r", "sha": "1"}]}), encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        bench.load_cases(path)
    assert "rediscover" in str(caught.value)


def test_a_case_that_supplies_half_a_reproduction_is_refused(tmp_path: Path):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": [{"id": "a", "repo": "o/r", "sha": "1", "candidate": "c"}]}),
                    encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        bench.load_cases(path)
    assert "not all" in str(caught.value)


def test_a_partial_run_does_not_replace_the_record(tmp_path):
    from repo_investigator import bench

    report = bench.summarise([{"id": "rediscover-auths", "verdict": "missed", "hit": False,
                               "expect": ["lib/a.dart"]}])
    json_path = tmp_path / "report.json"
    page_path = tmp_path / "report.md"

    written = bench.write_report(report, json_path=json_path, page_path=page_path, complete=False)

    assert written["json"] is None
    assert not json_path.exists()
    assert not page_path.exists()
