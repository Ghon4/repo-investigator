from pathlib import Path

from repo_investigator.report import render_map
from repo_investigator.stages.s1_map import build_static


def repo_json():
    return {
        "repo": "Ghon4/pkg",
        "pinned_sha": "0" * 40,
        "pinned_short": "000000000000",
        "test_command": {"cmd": "uv run pytest", "confidence": "high", "source": "pyproject.toml pytest config"},
        "languages": {"Python": {"files": 5, "bytes": 900, "pct": 90.0}},
        "description": "a fixture",
    }


def test_every_file_lands_in_a_module(sample_repo: Path, sample_files):
    static = build_static(sample_repo, sample_files, repo_json())
    assert static["validation"]["unassigned"] == []
    names = {module["name"] for module in static["modules"]}
    assert {"pkg.core", "pkg.util", "pkg.cli"} <= names


def test_imports_resolve_inside_the_repo(sample_repo: Path, sample_files):
    static = build_static(sample_repo, sample_files, repo_json())
    assert static["validation"]["imports_internal"] >= 3
    assert static["validation"]["imports_unresolved"] == 0
    edges = {tuple(edge) for edge in static["edges"]}
    assert ("pkg.core", "pkg.util") in edges
    assert ("pkg.cli", "pkg.core") in edges


def test_third_party_and_stdlib_are_named_separately(sample_repo: Path, sample_files):
    static = build_static(sample_repo, sample_files, repo_json())
    assert static["validation"]["imports_external"] >= 1
    assert static["validation"]["imports_stdlib"] >= 1


def test_entry_points_and_the_test_map(sample_repo: Path, sample_files):
    static = build_static(sample_repo, sample_files, repo_json())
    kinds = {point["kind"] for point in static["entry_points"]}
    assert "console script" in kinds
    assert "main guard" in kinds
    assert static["test_map"]["tests/test_core.py"] == ["pkg.core"]
    assert static["tests_to_code"]["pkg.core"] == ["tests/test_core.py"]


def test_module_groups_and_centrality(sample_repo: Path, sample_files):
    static = build_static(sample_repo, sample_files, repo_json())
    groups = {group["name"]: group for group in static["module_groups"]}
    assert groups["pkg"]["files"] == 4
    assert groups["tests"]["tests"] == 1
    core = next(module for module in static["modules"] if module["name"] == "pkg.core")
    assert core["importers"] >= 2


def test_data_files_are_counted_and_not_mapped(sample_repo: Path, sample_files):
    static = build_static(sample_repo, sample_files, repo_json())
    assert static["files"]["total"] == len(sample_files)
    assert static["files"]["code"] == 5
    assert static["files"]["data"] == 3
    assert static["files"]["parsed"] == 5


def test_a_language_without_an_adapter_is_named(sample_repo: Path, sample_files):
    (sample_repo / "lib").mkdir()
    (sample_repo / "lib" / "main.dart").write_text("void main() {}\n", encoding="utf-8")
    static = build_static(sample_repo, [*sample_files, "lib/main.dart"], repo_json())
    assert static["files"]["unsupported"] == {"Dart": 1}
    assert static["files"]["parsed"] == 5


def test_the_page_carries_the_checks(sample_repo: Path, sample_files):
    static = build_static(sample_repo, sample_files, repo_json())
    map_json = {
        "repo": "Ghon4/pkg",
        "pinned_sha": "0" * 40,
        "static": static,
        "model": {
            "purpose": "A fixture package that answers 42.",
            "modules": [{"name": "core", "role": "answers", "paths": ["src/pkg/core.py"]}],
            "risks": ["the answer depends on util"],
            "blast_radius": ["tests/test_core.py"],
            "confidence": "high",
            "provider": "fake",
            "model": "model",
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        },
        "decisions_sha256": "abc123",
    }
    page = render_map(map_json, repo_json())
    assert "# Map: Ghon4/pkg" in page
    assert "Every code file assigned to a module: yes" in page
    assert "uv run pytest" in page
    assert "## Where the risk sits" in page
