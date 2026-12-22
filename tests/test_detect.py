from pathlib import Path

from repo_investigator import detect


def test_classifies_common_licences():
    assert detect.classify_license("MIT License\n\nPermission is hereby granted, free of charge") == "MIT"
    assert detect.classify_license("Apache License\nVersion 2.0, January 2004") == "Apache-2.0"
    assert detect.classify_license("Mozilla Public License Version 2.0") == "MPL-2.0"
    assert detect.classify_license("nothing useful here") is None


def test_licence_marks_permissive_and_flags_the_rest(tmp_path: Path):
    (tmp_path / "LICENSE").write_text("MIT License\n\nPermission is hereby granted, free of charge\n", encoding="utf-8")
    result = detect.detect_license(tmp_path)
    assert result["spdx"] == "MIT" and result["permissive"] is True

    (tmp_path / "LICENSE").write_text("GNU GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007\n", encoding="utf-8")
    result = detect.detect_license(tmp_path)
    assert result["spdx"] == "GPL-3.0" and result["permissive"] is False


def test_api_licence_wins_over_the_file(tmp_path: Path):
    (tmp_path / "LICENSE").write_text("MIT License\n\nPermission is hereby granted, free of charge\n", encoding="utf-8")
    result = detect.detect_license(tmp_path, {"license": {"spdx_id": "Apache-2.0"}})
    assert result["spdx"] == "Apache-2.0" and result["source"] == "github-api"


def test_finds_a_cla_and_a_dco(tmp_path: Path):
    (tmp_path / "CONTRIBUTING.md").write_text("Please sign our Contributor License Agreement first.", encoding="utf-8")
    contributing = detect.detect_contributing(tmp_path)
    cla = detect.detect_cla(contributing["text"], tmp_path)
    assert cla["required"] is True and cla["kind"] == "cla"

    (tmp_path / "CONTRIBUTING.md").write_text("Commits must carry a Signed-off-by line.", encoding="utf-8")
    cla = detect.detect_cla(detect.detect_contributing(tmp_path)["text"], tmp_path)
    assert cla["required"] is True and cla["kind"] == "dco"


def test_no_cla_when_nothing_mentions_one(tmp_path: Path):
    (tmp_path / "CONTRIBUTING.md").write_text("Open an issue, then send a pull request.", encoding="utf-8")
    cla = detect.detect_cla(detect.detect_contributing(tmp_path)["text"], tmp_path)
    assert cla["required"] is False


def test_python_test_command_from_pyproject(sample_repo: Path, sample_files):
    result = detect.detect_test_command(sample_repo, sample_files)
    assert result["cmd"] == "uv run pytest"
    assert result["confidence"] == "high"


def test_makefile_wins(sample_repo: Path, sample_files):
    (sample_repo / "Makefile").write_text("test:\n\tpytest -q\n", encoding="utf-8")
    assert detect.detect_test_command(sample_repo, sample_files)["cmd"] == "make test"


def test_dart_and_flutter_commands(tmp_path: Path):
    (tmp_path / "pubspec.yaml").write_text("name: app\ndependencies:\n  flutter:\n    sdk: flutter\n", encoding="utf-8")
    assert detect.detect_test_command(tmp_path, [])["cmd"] == "flutter test"

    (tmp_path / "pubspec.yaml").write_text("name: pkg\ndev_dependencies:\n  test: ^1.25.0\n", encoding="utf-8")
    assert detect.detect_test_command(tmp_path, [])["cmd"] == "dart test"


def test_no_suite_is_reported_as_none(tmp_path: Path):
    result = detect.detect_test_command(tmp_path, ["main.py"])
    assert result["cmd"] is None and result["confidence"] == "none"


def test_language_mix_counts_files_and_bytes(sample_repo: Path, sample_files):
    mix = detect.language_mix(sample_repo, sample_files)
    assert mix["Python"]["files"] == 5
    assert "TOML" in mix


def test_ci_checks_are_read_from_the_workflow(tmp_path: Path):
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text("jobs:\n  test:\n    steps:\n      - run: ruff check .\n      - run: mypy .\n      - run: pytest\n", encoding="utf-8")
    ci = detect.detect_ci(tmp_path)
    assert ci["provider"] == "github-actions"
    assert ci["checks"] == {"lint": True, "type_check": True, "tests": True}
