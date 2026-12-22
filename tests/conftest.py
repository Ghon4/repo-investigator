from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def sample_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "pyproject.toml").write_text(
        "[project]\nname = 'pkg'\nrequires-python = '>=3.12'\n\n"
        "[project.scripts]\npkg = 'pkg.cli:main'\n\n[tool.pytest.ini_options]\ntestpaths = ['tests']\n",
        encoding="utf-8",
    )
    (root / "LICENSE").write_text(
        "MIT License\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\n",
        encoding="utf-8",
    )
    (root / "README.md").write_text("# pkg\n\nA small package used as a fixture.\n", encoding="utf-8")
    (root / "src" / "pkg" / "__init__.py").write_text("from .core import answer\n", encoding="utf-8")
    (root / "src" / "pkg" / "core.py").write_text(
        "import json\n\nfrom .util import double\n\n\nclass Answer:\n"
        "    def value(self) -> int:\n        return double(21)\n\n\n"
        "def answer() -> int:\n    return Answer().value()\n",
        encoding="utf-8",
    )
    (root / "src" / "pkg" / "util.py").write_text(
        "import os\n\n\ndef double(value: int) -> int:\n    return value * 2\n",
        encoding="utf-8",
    )
    (root / "src" / "pkg" / "cli.py").write_text(
        "from fastapi import FastAPI\n\nfrom .core import answer\n\napp = FastAPI()\n\n\n"
        "def main() -> int:\n    print(answer())\n    return 0\n\n\n"
        "if __name__ == '__main__':\n    raise SystemExit(main())\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_core.py").write_text(
        "from pkg.core import answer\n\n\ndef test_answer():\n    assert answer() == 42\n",
        encoding="utf-8",
    )
    return root


@pytest.fixture
def sample_files() -> list[str]:
    return [
        "pyproject.toml",
        "LICENSE",
        "README.md",
        "src/pkg/__init__.py",
        "src/pkg/core.py",
        "src/pkg/util.py",
        "src/pkg/cli.py",
        "tests/test_core.py",
    ]
