"""What a repository declares about itself: licence, CI, runtimes, test command."""

from __future__ import annotations

import json
import re
from pathlib import Path

PERMISSIVE = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "Unlicense"}

LANGUAGE_BY_SUFFIX = {
    ".py": "Python", ".pyi": "Python", ".dart": "Dart", ".js": "JavaScript",
    ".mjs": "JavaScript", ".cjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
    ".jsx": "JavaScript", ".java": "Java", ".kt": "Kotlin", ".go": "Go", ".rs": "Rust",
    ".rb": "Ruby", ".php": "PHP", ".cs": "C#", ".swift": "Swift", ".m": "Objective-C",
    ".c": "C", ".h": "C", ".cc": "C++", ".cpp": "C++", ".hpp": "C++", ".html": "HTML",
    ".css": "CSS", ".scss": "CSS", ".sql": "SQL", ".sh": "Shell", ".yml": "YAML",
    ".yaml": "YAML", ".md": "Markdown", ".ipynb": "Jupyter", ".toml": "TOML",
}

TEXT_SUFFIXES = set(LANGUAGE_BY_SUFFIX) | {".txt", ".cfg", ".ini", ".lock"}

CODE_LANGUAGES = {
    "Python", "Dart", "JavaScript", "TypeScript", "Java", "Kotlin", "Go", "Rust",
    "Ruby", "PHP", "C#", "Swift", "Objective-C", "C", "C++", "SQL", "Shell", "Jupyter",
}


def is_code(path: str) -> bool:
    """Code files are what the map is about. Data files are counted, not mapped."""
    return LANGUAGE_BY_SUFFIX.get(Path(path).suffix.lower()) in CODE_LANGUAGES

LICENSE_NAMES = ("LICENSE", "LICENCE", "COPYING", "UNLICENSE")


def language_mix(root: Path, files: list[str]) -> dict:
    counts: dict[str, dict] = {}
    for rel in files:
        suffix = Path(rel).suffix.lower()
        language = LANGUAGE_BY_SUFFIX.get(suffix)
        if not language:
            continue
        try:
            size = (root / rel).stat().st_size
        except OSError:
            continue
        entry = counts.setdefault(language, {"files": 0, "bytes": 0})
        entry["files"] += 1
        entry["bytes"] += size
    total = sum(entry["bytes"] for entry in counts.values()) or 1
    for entry in counts.values():
        entry["pct"] = round(100 * entry["bytes"] / total, 1)
    return dict(sorted(counts.items(), key=lambda item: -item[1]["bytes"]))


def license_file(root: Path) -> tuple[str | None, str]:
    for name in sorted(p for p in root.iterdir() if p.is_file()) if root.exists() else []:
        if name.name.upper().split(".")[0] in LICENSE_NAMES:
            text = name.read_text(encoding="utf-8", errors="replace")[:4000]
            return name.name, text
    return None, ""


def classify_license(text: str) -> str | None:
    lowered = text.lower()
    if "apache license" in lowered and "version 2.0" in lowered:
        return "Apache-2.0"
    if "mit license" in lowered or ("permission is hereby granted, free of charge" in lowered):
        return "MIT"
    if "gnu affero general public license" in lowered:
        return "AGPL-3.0"
    if "gnu general public license" in lowered and "version 3" in lowered:
        return "GPL-3.0"
    if "gnu general public license" in lowered and "version 2" in lowered:
        return "GPL-2.0"
    if "mozilla public license" in lowered:
        return "MPL-2.0"
    if "redistribution and use in source and binary forms" in lowered:
        if "neither the name" in lowered or "3." in lowered[:3000]:
            return "BSD-3-Clause"
        return "BSD-2-Clause"
    if "this is free and unencumbered software released into the public domain" in lowered:
        return "Unlicense"
    if "isc license" in lowered:
        return "ISC"
    return None


def detect_license(root: Path, api_license: dict | None = None) -> dict:
    api_spdx = None
    if isinstance(api_license, dict):
        api_spdx = (api_license.get("license") or {}).get("spdx_id")
    filename, text = license_file(root)
    sniffed = classify_license(text) if text else None
    spdx = api_spdx if api_spdx and api_spdx != "NOASSERTION" else sniffed
    return {
        "spdx": spdx,
        "permissive": spdx in PERMISSIVE,
        "file": filename,
        "source": "github-api" if api_spdx and api_spdx != "NOASSERTION" else ("file" if sniffed else "none"),
    }


def read_if_present(root: Path, *names: str) -> tuple[str | None, str]:
    for name in names:
        for candidate in (root / name, root / name.lower(), root / name.upper()):
            if candidate.is_file():
                return str(candidate.relative_to(root)), candidate.read_text(
                    encoding="utf-8", errors="replace"
                )
    return None, ""


def detect_contributing(root: Path) -> dict:
    path, text = read_if_present(root, "CONTRIBUTING.md", "CONTRIBUTING.rst", "CONTRIBUTING.txt", "CONTRIBUTING")
    coc_path, _ = read_if_present(root, "CODE_OF_CONDUCT.md", "CODE_OF_CONDUCT.rst", "CODE_OF_CONDUCT")
    return {
        "contributing": {"path": path, "chars": len(text)},
        "code_of_conduct": {"path": coc_path},
        "text": text,
    }


CLA_PATTERNS = [
    (r"contributor license agreement", "cla"),
    (r"\bCLA\b", "cla"),
    (r"developer certificate of origin", "dco"),
    (r"git commit -s", "dco"),
    (r"signed-off-by", "dco"),
]


def detect_cla(contributing_text: str, root: Path) -> dict:
    haystack = contributing_text
    for name in ("CLA.md", ".github/CLA.md", "docs/CLA.md"):
        candidate = root / name
        if candidate.is_file():
            haystack += "\n" + candidate.read_text(encoding="utf-8", errors="replace")
    lowered = haystack.lower()
    for pattern, kind in CLA_PATTERNS:
        match = re.search(pattern, haystack, flags=re.IGNORECASE)
        if match:
            start = max(0, match.start() - 80)
            return {
                "required": True,
                "kind": kind,
                "evidence": " ".join(haystack[start : match.end() + 80].split())[:240],
                "pattern": pattern,
            }
    if "license agreement" in lowered:
        return {"required": True, "kind": "cla", "evidence": "license agreement mentioned", "pattern": "license agreement"}
    return {"required": False, "kind": None, "evidence": "none found", "pattern": None}


def detect_ci(root: Path) -> dict:
    workflows = root / ".github" / "workflows"
    names: list[str] = []
    text = ""
    if workflows.is_dir():
        for path in sorted(workflows.glob("*.y*ml")):
            names.append(path.name)
            text += path.read_text(encoding="utf-8", errors="replace")
    provider = "github-actions" if names else None
    if not names:
        for other in (".gitlab-ci.yml", ".circleci/config.yml", "azure-pipelines.yml", ".travis.yml"):
            if (root / other).is_file():
                provider = other
                text = (root / other).read_text(encoding="utf-8", errors="replace")
                break
    checks = {
        "lint": any(tool in text for tool in ("ruff", "flake8", "pylint", "eslint", "dart analyze", "flutter analyze", "golangci")),
        "type_check": any(tool in text for tool in ("mypy", "pyright", "tsc --noEmit", "dart analyze")),
        "tests": "pytest" in text or "npm test" in text or "dart test" in text or "flutter test" in text,
    }
    return {"provider": provider, "workflows": names, "checks": checks}


def detect_runtimes(root: Path) -> dict:
    runtimes: dict[str, str] = {}
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        text = pyproject.read_text(encoding="utf-8", errors="replace")
        match = re.search(r'requires-python\s*=\s*"([^"]+)"', text)
        if match:
            runtimes["python"] = match.group(1)
    version_file = root / ".python-version"
    if version_file.is_file():
        runtimes.setdefault("python", version_file.read_text(encoding="utf-8").strip())
    runtime_txt = root / "runtime.txt"
    if runtime_txt.is_file():
        runtimes.setdefault("python", runtime_txt.read_text(encoding="utf-8").strip().removeprefix("python-"))
    pubspec = root / "pubspec.yaml"
    if pubspec.is_file():
        text = pubspec.read_text(encoding="utf-8", errors="replace")
        match = re.search(r"sdk:\s*['\"]?([><=\s]*[0-9][^'\"\n]*)", text)
        if match:
            runtimes["dart"] = match.group(1).strip()
        runtimes["flutter"] = "yes" if "flutter:" in text else "no"
    nvmrc = root / ".nvmrc"
    if nvmrc.is_file():
        runtimes["node"] = nvmrc.read_text(encoding="utf-8").strip()
    return runtimes


def detect_dart_package(root: Path) -> dict:
    pubspec = root / "pubspec.yaml"
    if not pubspec.is_file():
        return {"package": None}
    text = pubspec.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"^name:\s*([\w]+)", text, flags=re.MULTILINE)
    return {
        "package": match.group(1) if match else None,
        "flutter": "flutter:" in text,
    }


def detect_test_command(root: Path, files: list[str]) -> dict:
    """The command that runs the suite, or a reason there is not one."""
    pyproject = root / "pyproject.toml"
    pyproject_text = pyproject.read_text(encoding="utf-8", errors="replace") if pyproject.is_file() else ""
    has_pytest_config = "[tool.pytest" in pyproject_text or (root / "pytest.ini").is_file() or (root / "setup.cfg").is_file() and "pytest" in (root / "setup.cfg").read_text(encoding="utf-8", errors="replace")
    has_uv = (root / "uv.lock").is_file() or pyproject.is_file()
    has_tests = any(rel.startswith("tests/") or "/tests/" in rel for rel in files) or any(
        Path(rel).name.startswith("test_") for rel in files
    )
    has_python = any(rel.endswith(".py") for rel in files)

    makefile = root / "Makefile"
    if makefile.is_file():
        text = makefile.read_text(encoding="utf-8", errors="replace")
        if re.search(r"^test:", text, flags=re.MULTILINE):
            return {"cmd": "make test", "confidence": "high", "source": "Makefile test target"}
    if has_python and has_pytest_config:
        return {
            "cmd": "uv run pytest" if has_uv else "pytest",
            "confidence": "high",
            "source": "pyproject.toml pytest config" if "[tool.pytest" in pyproject_text else "pytest config file",
        }
    if has_python and has_tests:
        return {
            "cmd": "uv run pytest" if has_uv else "pytest",
            "confidence": "medium",
            "source": "tests directory and Python sources, no explicit pytest config",
        }
    if (root / "manage.py").is_file():
        return {"cmd": "python manage.py test", "confidence": "high", "source": "manage.py"}
    pubspec = root / "pubspec.yaml"
    if pubspec.is_file():
        text = pubspec.read_text(encoding="utf-8", errors="replace")
        if "flutter:" in text and "sdk: flutter" in text:
            return {"cmd": "flutter test", "confidence": "high", "source": "pubspec.yaml depends on the Flutter SDK"}
        if "test:" in text:
            return {"cmd": "dart test", "confidence": "high", "source": "pubspec.yaml depends on package:test"}
    package_json = root / "package.json"
    if package_json.is_file():
        try:
            data = json.loads(package_json.read_text(encoding="utf-8", errors="replace"))
        except json.JSONDecodeError:
            data = {}
        script = (data.get("scripts") or {}).get("test")
        if script:
            return {"cmd": "npm test", "confidence": "high", "source": f"package.json scripts.test: {script}"}
    if (root / "tox.ini").is_file():
        return {"cmd": "tox", "confidence": "medium", "source": "tox.ini"}
    if (root / "go.mod").is_file():
        return {"cmd": "go test ./...", "confidence": "high", "source": "go.mod"}
    if (root / "Cargo.toml").is_file():
        return {"cmd": "cargo test", "confidence": "high", "source": "Cargo.toml"}
    return {"cmd": None, "confidence": "none", "source": "no suite found"}


def detect_issue_labels(labels: list[dict]) -> list[str]:
    return sorted({label.get("name", "") for label in labels if label.get("name")})
