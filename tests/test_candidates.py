from pathlib import Path

import pytest

from repo_investigator.candidates import (
    Candidate,
    check_bar,
    dedupe,
    find_contradictions,
    from_failing_test,
    from_issue,
    hypothesis_page,
    triage_issues,
)
from repo_investigator.runlog import Run
from repo_investigator.stages import Context
from repo_investigator.stages import s2_pick

STATIC = {
    "modules": [
        {"name": "pkg.core", "path": "src/pkg/core.py", "symbols": 3, "importers": 2},
        {"name": "pkg.cli", "path": "src/pkg/cli.py", "symbols": 2, "importers": 0},
        {"name": "pkg.util", "path": "src/pkg/util.py", "symbols": 1, "importers": 1},
        {"name": "pkg.orphan", "path": "src/pkg/orphan.py", "symbols": 1, "importers": 0},
    ],
    "symbols": [
        {"name": "answer", "qualname": "answer", "kind": "function", "module": "pkg.core",
         "path": "src/pkg/core.py", "line": 12},
        {"name": "double", "qualname": "double", "kind": "function", "module": "pkg.util",
         "path": "src/pkg/util.py", "line": 4},
    ],
    "tests_to_code": {"pkg.core": ["tests/test_core.py"]},
    "reachable_modules": ["pkg.cli", "pkg.core", "pkg.util"],
    "entry_points": [{"kind": "console script", "detail": "pkg = pkg.cli:main"}],
    "docstrings": [{"path": "src/pkg/core.py", "text": "answer: returns 42"}],
}

REPO = {"repo": "Ghon4/pkg", "pinned_sha": "0" * 40, "test_command": {"cmd": "uv run pytest"}}


def candidate(**overrides) -> Candidate:
    base = dict(
        id="issue-1", source="issue", title="answer() returns 41",
        summary="Calling answer() returns 41 where the documented result is 42.",
        where=["src/pkg/core.py"], symbols=["answer"],
        correct="answer() returns 42.", proof="uv run python -c 'from pkg.core import answer; answer()'",
        failing_test="tests/test_core.py::test_answer", est_lines=4, est_files=1,
        behaviour="module-visible",
    )
    base.update(overrides)
    return Candidate(**base)


def test_a_real_defect_clears_every_rule():
    subject = candidate()
    bar = check_bar(subject, STATIC, REPO)
    assert subject.verdict == "clears"
    assert all(rule["ok"] for rule in bar.values())


def test_documentation_only_is_rejected():
    subject = candidate(where=["README.md"], symbols=[])
    check_bar(subject, {**STATIC, "modules": [*STATIC["modules"], {"name": "readme", "path": "README.md"}]}, REPO)
    assert subject.verdict == "rejected"
    assert "documentation only" in subject.bar["behaviour"]["reason"]


def test_a_manifest_bump_is_rejected():
    subject = candidate(where=["pyproject.toml"], symbols=[])
    check_bar(subject, {**STATIC, "modules": [*STATIC["modules"], {"name": "pyproject", "path": "pyproject.toml"}]}, REPO)
    assert "manifest or dependency" in subject.bar["behaviour"]["reason"]


def test_style_work_is_rejected():
    subject = candidate(title="Fix typo in docstring")
    check_bar(subject, STATIC, REPO)
    assert subject.verdict == "rejected"
    assert "style work" in subject.bar["behaviour"]["reason"]


def test_a_file_outside_the_repo_is_rejected():
    subject = candidate(where=["src/pkg/nope.py"])
    check_bar(subject, STATIC, REPO)
    assert "not in the repo" in subject.bar["paths_exist"]["reason"]


def test_an_unreachable_module_is_rejected():
    subject = candidate(where=["src/pkg/orphan.py"], symbols=[])
    check_bar(subject, STATIC, REPO)
    assert "nothing reaches this module" in subject.bar["reachable"]["reason"]


def test_a_fix_over_the_cap_is_rejected():
    subject = candidate(est_lines=120, est_files=5)
    check_bar(subject, STATIC, REPO)
    assert "over the cap" in subject.bar["small_fix"]["reason"]


def test_a_proof_without_a_command_or_file_is_rejected():
    subject = candidate(proof="it is obviously wrong when you look at it")
    check_bar(subject, STATIC, REPO)
    assert "neither a command nor a file" in subject.bar["fast_repro"]["reason"]


def test_symbols_that_do_not_exist_are_rejected():
    subject = candidate(symbols=["not_a_symbol"])
    check_bar(subject, STATIC, REPO)
    assert "none of the named symbols" in subject.bar["symbols_exist"]["reason"]


def test_the_hypothesis_page_carries_the_bar():
    subject = candidate()
    check_bar(subject, STATIC, REPO)
    page = hypothesis_page(subject, "Ghon4/pkg", "0" * 40)
    assert "# Candidate issue-1" in page
    assert "## The test that would fail" in page
    assert "| behaviour | yes |" in page
    assert "Verdict: **clears**" in page


def test_a_failing_test_becomes_a_candidate():
    subject = from_failing_test({"test": "tests/test_core.py::test_answer", "error": "assert 41 == 42"}, 0)
    assert subject.source == "failing-test"
    assert subject.where == ["tests/test_core.py"]
    assert "test_answer" in subject.title


class FakeModel:
    def __init__(self, payloads: dict):
        self.payloads = payloads
        self.calls = 0

    def complete_json(self, stage, system, user, schema, max_repairs=1):
        self.calls += 1
        payload = self.payloads.get(stage, {"candidates": []})
        return payload, type("Reply", (), {"usage": type("Usage", (), {"to_dict": lambda self: {"prompt_tokens": 10, "completion_tokens": 5}})()})()


def test_issue_triage_returns_candidates():
    payload = {
        "candidates": [
            {
                "issue_number": 7, "title": "answer returns 41",
                "summary": "Calling answer() returns 41 where the documented result is 42.",
                "where": ["src/pkg/core.py"], "symbols": ["answer"], "correct": "answer() returns 42.",
                "proof": "uv run python -c 'from pkg.core import answer; answer()'",
                "failing_test": "tests/test_core.py::test_answer", "est_lines": 4, "est_files": 1,
                "behaviour": "module-visible",
            }
        ]
    }
    model = FakeModel({"s2": payload})
    candidates, note = triage_issues(
        model, [{"number": 7, "title": "answer returns 41", "body": "steps", "labels": []}], STATIC, REPO
    )
    assert note["found"] == 1
    assert candidates[0].id == "issue-7"
    assert candidates[0].evidence["issue_number"] == 7


def test_no_issues_means_no_model_call():
    model = FakeModel({})
    candidates, note = triage_issues(model, [], STATIC, REPO)
    assert candidates == []
    assert note["status"] == "skipped"
    assert model.calls == 0


def test_contradictions_are_read_one_promise_at_a_time(tmp_path: Path):
    (tmp_path / "README.md").write_text(
        "# pkg\n\nanswer() will always return 42, whatever the input is.\n", encoding="utf-8"
    )
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "core.py").write_text("def answer():\n    return 41\n", encoding="utf-8")
    payload = {
        "promise": "answer: returns 42",
        "verdict": "breaks",
        "why": "the code returns 41",
        "candidate": {
            "title": "answer returns 41 but the promise says 42",
            "summary": "The code returns 41 where the documented result is 42.",
            "where": ["src/pkg/core.py"], "symbols": ["answer"], "correct": "answer() returns 42.",
            "proof": "uv run python -c 'from pkg.core import answer; answer()'",
            "est_lines": 3, "est_files": 1, "behaviour": "module-visible",
        },
    }
    model = FakeModel({"s2": payload})
    candidates, note = find_contradictions(model, STATIC, REPO, tmp_path)
    assert note["promises_checked"] >= 1
    assert note["breaks"] == 1
    assert note["found"] == 1
    assert candidates[0].source == "contradiction"
    assert candidates[0].evidence["promise"].startswith("answer() will always return 42")


def test_a_promise_the_code_keeps_makes_no_candidate(tmp_path: Path):
    (tmp_path / "README.md").write_text(
        "# pkg\n\nanswer() will always return 42, whatever the input is.\n", encoding="utf-8"
    )
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "core.py").write_text("def answer():\n    return 42\n", encoding="utf-8")
    model = FakeModel({"s2": {"promise": "answer: returns 42", "verdict": "keeps", "why": "it returns 42",
                              "candidate": None}})
    candidates, note = find_contradictions(model, STATIC, REPO, tmp_path)
    assert candidates == []
    assert note["keeps"] >= 1
    assert note["found"] == 0


def test_duplicates_are_dropped():
    first = candidate()
    second = candidate(id="issue-9")
    assert [item.id for item in dedupe([first, second])] == ["issue-1"]


def _prepared_run(tmp_path: Path, issues: list) -> Context:
    run = Run.create(tmp_path / "runs", "Ghon4/pkg")
    run.meta["pinned_sha"] = "0" * 40
    run.write_json("stages/s0/repo.json", {**REPO, "issues": issues, "baseline": {"status": "ran", "failed_tests": []}})
    run.write_json("stages/s1/static.json", STATIC)
    run.write_json("stages/s1/map.json", {"repo": "Ghon4/pkg"})
    (run.work_dir / "repo").mkdir(parents=True, exist_ok=True)
    (run.work_dir / "repo" / "README.md").write_text("# pkg\n\nanswer() returns 42.\n", encoding="utf-8")
    return Context(run=run, repo="Ghon4/pkg", owner="Ghon4", name="pkg", model=None)


def test_the_stage_stops_when_nothing_clears(tmp_path: Path):
    ctx = _prepared_run(tmp_path, [])
    ctx.model = FakeModel({"s2": {"candidates": []}})
    outcome = s2_pick.run(ctx)
    assert outcome.status == "stopped"
    assert "nothing worth a PR here" in outcome.reason
    assert ctx.run.read_json("stages/s2/candidates.json")["clearing"] == []


def test_the_stage_keeps_three_at_most(tmp_path: Path):
    issues = [{"number": n, "title": f"bug {n}", "body": "steps"} for n in range(1, 5)]
    ctx = _prepared_run(tmp_path, issues)
    places = [
        ("src/pkg/core.py", "answer"),
        ("src/pkg/cli.py", "main"),
        ("src/pkg/util.py", "double"),
        ("src/pkg/core.py", "double"),
    ]
    payload = {
        "candidates": [
            {
                "issue_number": n, "title": f"behaviour {n} is wrong",
                "summary": "Calling this returns the wrong value where the documented result differs.",
                "where": [path], "symbols": [symbol], "correct": "It returns what the docs say.",
                "proof": "uv run python -c 'import pkg; pkg.run()'",
                "failing_test": "tests/test_core.py::test_answer", "est_lines": 4, "est_files": 1,
                "behaviour": "module-visible",
            }
            for n, (path, symbol) in enumerate(places, start=1)
        ]
    }
    ctx.model = FakeModel({"s2": payload})
    outcome = s2_pick.run(ctx)
    assert outcome.status == "done"
    assert outcome.checks["candidates"] == 4
    assert outcome.checks["clearing"] == 3
    assert len(list((ctx.run.path / "stages/s2").glob("candidate-*.md"))) == 3


def test_the_stage_drops_duplicates_before_counting(tmp_path: Path):
    issues = [{"number": n, "title": f"bug {n}", "body": "steps"} for n in (1, 2)]
    ctx = _prepared_run(tmp_path, issues)
    payload = {
        "candidates": [
            {
                "issue_number": n, "title": f"answer returns {n}",
                "summary": "Calling answer() returns the wrong number where the documented result is 42.",
                "where": ["src/pkg/core.py"], "symbols": ["answer"], "correct": "answer() returns 42.",
                "proof": "uv run python -c 'from pkg.core import answer; answer()'",
                "failing_test": "tests/test_core.py::test_answer", "est_lines": 4, "est_files": 1,
                "behaviour": "module-visible",
            }
            for n in (1, 2)
        ]
    }
    ctx.model = FakeModel({"s2": payload})
    outcome = s2_pick.run(ctx)
    assert outcome.checks["candidates"] == 1


def test_a_failing_test_names_its_own_file_not_its_description():
    from repo_investigator.candidates import from_failing_test

    candidate = from_failing_test(
        {"test": "Auth-B depends on the path", "suite": "test/auth_b_test.dart"}, 0
    )
    assert candidate is not None
    assert candidate.where == ["test/auth_b_test.dart"]


def test_a_failing_test_with_no_file_and_no_path_is_dropped():
    from repo_investigator.candidates import from_failing_test

    assert from_failing_test({"test": "something went wrong", "error": ""}, 0) is None


def test_the_contradiction_pass_is_given_code_and_not_only_names(tmp_path):
    from pathlib import Path

    from repo_investigator.candidates import _excerpt_map

    root = Path(tmp_path)
    (root / "lib").mkdir()
    (root / "lib" / "ledger.dart").write_text("int available() => 0;\n" * 3, encoding="utf-8")
    static = {"modules": [{"name": "ledger", "path": "lib/ledger.dart", "lines": 3},
                          {"name": "x", "path": "test/x_test.dart", "lines": 99}]}
    excerpts = _excerpt_map(root, static, "the ledger promises available", [])
    assert "lib/ledger.dart" in excerpts
    assert "int available() => 0;" in excerpts["lib/ledger.dart"]
    assert "test/x_test.dart" not in excerpts


def test_a_failing_test_can_clear_the_bar_because_it_is_its_own_entry_point():
    from repo_investigator.candidates import Candidate, check_bar

    static = {
        "modules": [{"name": "ledger", "path": "lib/ledger.dart"}],
        "symbols": [],
        "reachable_modules": ["ledger"],
        "tests_to_code": {"ledger": ["test/ledger_test.dart"]},
    }
    candidate = Candidate(
        id="failing-test-0", source="failing-test", title="A test already fails",
        summary="The suite reports a failure on the pinned commit.",
        where=["test/ledger_test.dart"], symbols=[], correct="The assertion holds.",
        proof="Run `dart test test/ledger_test.dart` and read the failure.",
        failing_test="a fails", est_lines=10, est_files=1, behaviour="module-visible",
    )
    bar = check_bar(candidate, static, {})
    assert bar["paths_exist"]["ok"] is True
    assert bar["reachable"]["ok"] is True
    assert bar["fast_repro"]["ok"] is True


def test_a_test_that_is_meant_to_fail_is_not_a_defect():
    from repo_investigator.candidates import from_failing_test

    assert from_failing_test(
        {"test": "INTENTIONAL FAIL: Auth-B depends on the path",
         "suite": "test/intentional_fail_auth_b_path_dependent_test.dart"}, 0
    ) is None
    assert from_failing_test(
        {"test": "a real failure", "suite": "test/ledger_test.dart"}, 0
    ) is not None


def test_a_module_that_contradicts_itself_becomes_a_candidate(tmp_path: Path):
    from repo_investigator.candidates import find_disagreements

    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "core.py").write_text(
        "def closing(rows):\n    return sum(rows)\n\ndef available(rows):\n    return sum(rows)\n",
        encoding="utf-8",
    )
    payload = {
        "module": "src/pkg/core.py",
        "found": True,
        "why": "available sums every row while closing sums only settled rows",
        "candidate": {
            "title": "available counts rows closing leaves out",
            "summary": "available sums every row where closing sums only the settled ones.",
            "where": ["src/pkg/core.py"], "symbols": ["available"], "correct": "available matches closing.",
            "proof": "uv run python -c 'from pkg.core import available; available([])'",
            "est_lines": 4, "est_files": 1, "behaviour": "module-visible",
        },
    }
    model = FakeModel({"s2": payload})
    candidates, note = find_disagreements(model, STATIC, REPO, tmp_path)
    assert note["modules_read"] >= 1
    assert note["modules"] == ["src/pkg/core.py"]
    assert note["found"] == 1
    assert candidates[0].source == "disagreement"
    assert candidates[0].id == "disagreement-1"


def test_a_module_that_keeps_its_rules_makes_no_candidate(tmp_path: Path):
    from repo_investigator.candidates import find_disagreements

    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "core.py").write_text("def answer():\n    return 42\n", encoding="utf-8")
    model = FakeModel({"s2": {"module": "src/pkg/core.py", "found": False, "why": "one path, one rule",
                              "candidate": None}})
    candidates, note = find_disagreements(model, STATIC, REPO, tmp_path)
    assert candidates == []
    assert note["found"] == 0


def test_a_module_is_shown_with_the_callers_that_use_it(tmp_path: Path):
    from repo_investigator.candidates import _caller_excerpts

    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "ledger.dart").write_text("int available() => 0;\n", encoding="utf-8")
    (tmp_path / "lib" / "auth.dart").write_text(
        "import 'ledger.dart';\n\nfinal a = available();\nfinal b = unrelated();\n", encoding="utf-8"
    )
    static = {
        "modules": [{"module": "ledger", "path": "lib/ledger.dart"},
                    {"module": "auth", "path": "lib/auth.dart"}],
        "edges": [["auth", "ledger"]],
        "symbols": [
            {"name": "available", "qualname": "available", "kind": "function",
             "path": "lib/ledger.dart", "line": 1},
            {"name": "hidden", "qualname": "_hidden", "kind": "function",
             "path": "lib/ledger.dart", "line": 2},
        ],
    }

    callers = _caller_excerpts(tmp_path, static, {"lib/ledger.dart": "the module body"})

    shown = callers["lib/ledger.dart"]
    assert "lib/auth.dart:" in shown
    assert "available()" in shown
    assert "unrelated()" not in shown


def test_a_private_name_does_not_make_a_caller_excerpt(tmp_path: Path):
    from repo_investigator.candidates import _caller_excerpts

    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "ledger.dart").write_text("int _hidden() => 0;\n", encoding="utf-8")
    (tmp_path / "lib" / "auth.dart").write_text("final a = _hidden();\n", encoding="utf-8")
    static = {
        "modules": [{"module": "ledger", "path": "lib/ledger.dart"},
                    {"module": "auth", "path": "lib/auth.dart"}],
        "edges": [["auth", "ledger"]],
        "symbols": [{"name": "_hidden", "qualname": "_hidden", "kind": "function",
                     "path": "lib/ledger.dart", "line": 1}],
    }

    assert _caller_excerpts(tmp_path, static, {"lib/ledger.dart": "body"}) == {}
