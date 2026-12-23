from pathlib import Path

from repo_investigator import reproducer
from repo_investigator.runlog import Run
from repo_investigator.stages import Context
from repo_investigator.stages import s3_prove


def _candidate() -> dict:
    return {
        "id": "fix-9de9bac", "source": "contradiction", "title": "importing the package loads the app",
        "summary": "s", "where": ["src/python_ai/__init__.py"], "symbols": ["app"],
        "correct": "c", "proof": "p", "failing_test": "f", "est_lines": 18, "est_files": 2,
        "behaviour": "module-visible",
    }


def test_a_script_that_does_not_prove_is_not_repaired_without_a_model(tmp_path: Path, monkeypatch):
    run = Run.create(tmp_path / "runs", "Ghon4/document-chat-rag")
    run.write_json(
        "stages/s0/repo.json",
        {"repo": "Ghon4/document-chat-rag", "pinned_sha": "0" * 40,
         "test_command": {"cmd": "uv run pytest"}},
    )
    (run.work_dir / "repo").mkdir(parents=True)
    script = tmp_path / "repro.py"
    script.write_text(
        "import sys\n\nprint('nothing to see')\nif False:\n    print('SOME_MARKER')\n",
        encoding="utf-8",
    )

    calls = {"repair": 0}

    def fake_run_script(tree, command, *, execute, extra_path=None):
        return reproducer.Run(ok=False, exit_code=1, seconds=0.1, stderr="ImportError: no fastapi")

    def fake_repair(*args, **kwargs):
        calls["repair"] += 1
        raise AssertionError("a run without a model must not ask for a repair")

    monkeypatch.setattr(s3_prove, "run_script", fake_run_script)
    monkeypatch.setattr(s3_prove, "repair_script", fake_repair)

    ctx = Context(run=run, repo="Ghon4/document-chat-rag", owner="Ghon4", name="document-chat-rag",
                  model=None, options={"candidate": _candidate(), "script_file": str(script),
                                       "marker": "SOME_MARKER", "execute": True})
    outcome = s3_prove.run(ctx)
    assert calls["repair"] == 0
    assert outcome.status == "stopped"
    assert "without printing" in (outcome.reason or "")


def test_a_python_test_runs_with_the_repo_s_own_pytest():
    from repo_investigator.testwriter import python_argv

    assert python_argv("uv run pytest", "tests/test_x.py") == ["uv", "run", "pytest", "-q", "tests/test_x.py"]
    assert python_argv("pytest", "tests/test_x.py") == ["pytest", "-q", "tests/test_x.py"]
    assert python_argv("", "tests/test_x.py") == ["python", "-m", "pytest", "-q", "tests/test_x.py"]


def test_the_suite_runs_with_the_repo_s_own_pytest_too():
    from repo_investigator.testwriter import python_argv

    assert python_argv("uv run pytest", "") == ["uv", "run", "pytest", "-q"]
