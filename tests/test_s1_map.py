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
    (sample_repo / "cmd").mkdir()
    (sample_repo / "cmd" / "main.go").write_text("package main\n", encoding="utf-8")
    static = build_static(sample_repo, [*sample_files, "cmd/main.go"], repo_json())
    assert static["files"]["unsupported"] == {"Go": 1}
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


def dart_repo(tmp_path: Path) -> tuple[Path, list[str], dict]:
    root = tmp_path / "dartpkg"
    (root / "lib" / "src").mkdir(parents=True)
    (root / "test").mkdir()
    (root / "pubspec.yaml").write_text(
        "name: sample\ndependencies:\n  flutter:\n    sdk: flutter\n", encoding="utf-8"
    )
    (root / "lib" / "sample.dart").write_text(
        "export 'src/core.dart';\n", encoding="utf-8"
    )
    (root / "lib" / "src" / "core.dart").write_text(
        "import 'util.dart';\nimport 'package:flutter/widgets.dart';\n\n"
        "class Core {\n  int value() => 1;\n}\n",
        encoding="utf-8",
    )
    (root / "lib" / "src" / "util.dart").write_text("int twice(int v) => v * 2;\n", encoding="utf-8")
    (root / "test" / "core_test.dart").write_text(
        "import 'package:sample/src/core.dart';\n", encoding="utf-8"
    )
    files = [
        "pubspec.yaml",
        "lib/sample.dart",
        "lib/src/core.dart",
        "lib/src/util.dart",
        "test/core_test.dart",
    ]
    data = {
        "repo": "Ghon4/sample",
        "pinned_sha": "0" * 40,
        "pinned_short": "000000000000",
        "test_command": {"cmd": "flutter test", "confidence": "high", "source": "pubspec.yaml"},
        "languages": {"Dart": {"files": 4, "bytes": 400, "pct": 100.0}},
        "dart": {"package": "sample", "flutter": True},
    }
    return root, files, data


def test_a_dart_package_maps_through_its_own_package_name(tmp_path: Path):
    root, files, data = dart_repo(tmp_path)
    static = build_static(root, files, data)
    assert static["files"]["parsed"] == 4
    assert static["files"]["unsupported"] == {}
    assert static["validation"]["imports_unresolved"] == 0
    assert static["validation"]["imports_internal"] == 3
    assert static["validation"]["imports_external"] == 1
    edges = {tuple(edge) for edge in static["edges"]}
    assert ("sample", "src.core") in edges
    assert ("src.core", "src.util") in edges
    assert static["test_map"]["test/core_test.dart"] == ["src.core"]
    names = {module["name"] for module in static["modules"]}
    assert {"src.core", "src.util", "sample"} <= names


def test_dart_entry_points_are_found(tmp_path: Path):
    root, files, data = dart_repo(tmp_path)
    (root / "bin").mkdir()
    (root / "bin" / "tool.dart").write_text(
        "import 'package:sample/src/core.dart';\n\nvoid main(List<String> args) {\n  Core();\n}\n",
        encoding="utf-8",
    )
    static = build_static(root, [*files, "bin/tool.dart"], data)
    kinds = {(point["kind"], point.get("path")) for point in static["entry_points"]}
    assert ("dart executable", "bin/tool.dart") in kinds
    assert ("dart main", "bin/tool.dart") in kinds
    assert "src.core" in static["reachable_modules"]
    assert "bin.tool" in static["reachable_modules"]
