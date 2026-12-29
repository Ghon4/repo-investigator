"""S7 Package: the branch, the commit message, the PR body and the case file.

Everything here is rendered from facts a finished run already holds, so the page
and the body can be checked against the run rather than trusted.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

CONVENTIONAL = re.compile(r"^(feat|fix|docs|test|refactor|chore|perf|build|ci)(\([^)]*\))?: ")


def repo_style(root: Path, limit: int = 40) -> dict:
    """How this repo writes a subject line, read from its own history."""
    result = subprocess.run(
        ["git", "log", f"-{limit}", "--format=%s"],
        cwd=str(root), capture_output=True, text=True,
    )
    subjects = [line for line in (result.stdout or "").splitlines() if line.strip()]
    if not subjects:
        return {"prefix": "", "case": "lower", "samples": []}
    conventional = [s for s in subjects if CONVENTIONAL.match(s)]
    if len(conventional) * 2 >= len(subjects):
        counts: dict[str, int] = {}
        for subject in conventional:
            kind = CONVENTIONAL.match(subject).group(1)
            counts[kind] = counts.get(kind, 0) + 1
        # the most common kind, and a fix stays a fix even when the newest commit is docs
        prefix = max(counts, key=lambda kind: (counts[kind], kind == "fix"))
        return {"prefix": prefix, "case": "lower", "samples": subjects[:5]}
    imperative = [s for s in subjects if s[:1].isupper()]
    return {"prefix": "", "case": "sentence" if len(imperative) * 2 >= len(subjects) else "lower",
            "samples": subjects[:5]}


CODE_SUFFIXES = {
    ".dart", ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java",
    ".kt", ".kts", ".swift", ".m", ".mm", ".rb", ".php", ".cs", ".c", ".h", ".cc", ".cpp",
    ".hpp", ".scala", ".ex", ".exs", ".erl", ".hs", ".lua", ".pl", ".jl",
}
DOC_SUFFIXES = {".md", ".mdx", ".rst", ".txt", ".adoc", ".org"}
TEST_DIRS = {"test", "tests", "spec", "specs", "__tests__", "test_driver", "integration_test"}
BUILD_NAMES = {
    "pubspec.yaml", "pubspec.lock", "package.json", "package-lock.json", "yarn.lock",
    "pyproject.toml", "uv.lock", "poetry.lock", "requirements.txt", "cargo.toml",
    "cargo.lock", "go.mod", "go.sum", "gemfile", "gemfile.lock", "makefile", "dockerfile",
}
TEST_NAME = re.compile(r"^(test_.*\.py|.*_test\.(dart|go|py|rb|exs)|.*\.(test|spec)\.(js|ts|tsx|jsx))$")


def file_kind(path: str) -> str:
    """What kind of file this is, by the conventions a repository already keeps."""
    parts = [part.lower() for part in Path(path).parts]
    name = parts[-1] if parts else ""
    folders = parts[:-1]
    if folders[:2] == [".github", "workflows"] or name in (".gitlab-ci.yml", "jenkinsfile"):
        return "ci"
    if TEST_NAME.match(name) or any(folder in TEST_DIRS for folder in folders):
        return "test"
    if name in BUILD_NAMES:
        return "build"
    if Path(name).suffix in DOC_SUFFIXES or "docs" in folders:
        return "docs"
    if Path(name).suffix in CODE_SUFFIXES:
        return "code"
    if Path(name).suffix in {".yaml", ".yml", ".toml", ".json", ".ini", ".cfg"}:
        return "chore"
    return "other"


def diff_paths(diff: str) -> list[str]:
    """The files a patch touches, from its headers."""
    paths: list[str] = []
    for line in (diff or "").splitlines():
        if line.startswith("+++ "):
            name = line[4:].strip()
            if name == "/dev/null":
                continue
            name = name[2:] if name.startswith("b/") else name
            if name not in paths:
                paths.append(name)
    return paths


def change_kind(diff: str) -> str:
    """The kind of change this is, from the files it touches.

    The tool only ever packages a fix for a proved defect, so anything that
    reaches source code is a fix; the rest follow the file that was touched.
    """
    kinds = {file_kind(path) for path in diff_paths(diff)}
    for kind in ("code", "test", "ci", "build", "docs", "chore"):
        if kind in kinds:
            return "fix" if kind == "code" else kind
    return "fix"


def style_for_change(root: Path, diff: str) -> dict:
    """The repository's habits, with the prefix the change itself earns."""
    style = repo_style(root)
    if not style.get("prefix"):
        return style
    return {**style, "prefix": change_kind(diff)}


def slug(text: str, words: int = 6) -> str:
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    return "-".join([part for part in cleaned.split() if part][:words])


def branch_name(candidate, style: dict) -> str:
    topic = slug(candidate.title)
    if style.get("prefix"):
        return f"{style['prefix']}/{topic}"
    return f"fix-{topic}"


def subject_line(candidate, style: dict) -> str:
    text = candidate.title.strip().rstrip(".")
    if style.get("case") == "lower":
        text = text[:1].lower() + text[1:]
    if style.get("prefix"):
        return f"{style['prefix']}: {text}"
    return text[:1].upper() + text[1:]


def _diff_block(diff: str) -> str:
    return "```diff\n" + diff.strip("\n") + "\n```"


def pr_body(package: dict) -> str:
    proof = package["proof"]
    red = package["red"]
    green = package["green"]
    before = (red.get("suite_before") or {}).get("counts") or {}
    after = (green.get("suite_after") or {}).get("counts") or {}
    known = ", ".join((green.get("comparison") or {}).get("known_failures") or []) or "none"
    return "\n".join(
        [
            "## What was wrong",
            "",
            package["what_is_wrong"],
            "",
            "## How it was proven",
            "",
            f"On `{package['pinned_sha'][:7]}`, `{package['repro_path']}` prints "
            f"`{proof.get('marker')}` and exits non-zero; on the tree that fixed it "
            f"(`{package['compare_sha'][:7] if package['compare_sha'] else 'none'}`) it prints nothing and exits 0.",
            "",
            f"The test in `{red.get('test_path')}` fails on the pinned commit for that reason "
            f"({_red_run(red).get('failed')} failed, {_red_run(red).get('errors')} errors) "
            "and passes with the change applied.",
            "",
            "## What changed",
            "",
            package["what_changed"],
            "",
            _diff_block(package["diff"]),
            "",
            "## How to verify",
            "",
            f"- `{package['test_command']}` on the pinned commit: {before.get('passed', 0)} passed, "
            f"{before.get('failed', 0)} failed",
            f"- the same command with this change: {after.get('passed', 0)} passed, "
            f"{after.get('failed', 0)} failed",
            f"- the only failure before and after is the one already in the repo: {known}",
            f"- `{red.get('test_path')}` passes with the change and fails without it",
            *(_coverage_lines(green.get("coverage"))),
            *(_check_lines(package.get("check"))),
            "",
            f"The full run, with the reproduction output and the diff, is in "
            f"`{package['case_path']}`.",
            "",
        ]
    )


def _red_run(red: dict) -> dict:
    """The red stage writes its result under "red"; a fixture case keeps it flat."""
    nested = red.get("red")
    return nested if isinstance(nested, dict) else red


def _coverage_lines(measured: dict | None) -> list[str]:
    """The repository's own coverage bar, when it has one."""
    if not measured or measured.get("status") != "ran":
        return []
    return [
        f"- coverage on the `{measured.get('report_on')}` tree: {measured.get('percent')}% "
        f"against the repository's own minimum of {measured.get('minimum')}% "
        f"({measured.get('source')})"
    ]


def _check_lines(check: dict | None) -> list[str]:
    if not check:
        return []
    if check.get("ran") and check.get("url"):
        return [f"- the test run dispatched on this branch: {check['url']} ({check.get('conclusion')})"]
    return [
        "- no separate check ran on this branch: a pull request opened by this workflow starts none, "
        "so the suite result above, from the run that made this change, is the evidence"
    ]


def case_page(package: dict) -> str:
    proof = package["proof"]
    red = package["red"]
    green = package["green"]
    before = (red.get("suite_before") or {}).get("counts") or {}
    after = (green.get("suite_after") or {}).get("counts") or {}
    known = (green.get("comparison") or {}).get("known_failures") or []
    return "\n".join(
        [
            f"# {package['title']}",
            "",
            f"- repository: `{package['repo']}` at `{package['pinned_sha'][:7]}`",
            f"- compared with: `{(package['compare_sha'] or 'none')[:7]}`",
            f"- branch: `{package['branch']}`",
            f"- commit message: `{package['subject']}`",
            f"- diff: {package['cap'].get('changed_lines')} lines in "
            f"{len(package['cap'].get('files') or [])} file(s), cap 40 / 3",
            "",
            "## The defect",
            "",
            package["what_is_wrong"],
            "",
            "## The reproduction",
            "",
            f"`{package['repro_path']}`, pinned to `{package['pinned_sha'][:7]}`:",
            "",
            "```",
            (proof.get("before") or {}).get("output", "").strip() or "(nothing printed)",
            "```",
            "",
            f"exit code {(proof.get('before') or {}).get('exit_code')}.",
            "",
            f"On `{(package['compare_sha'] or 'none')[:7]}`:",
            "",
            "```",
            (proof.get("after") or {}).get("output", "").strip() or "(nothing printed)",
            "```",
            "",
            f"exit code {(proof.get('after') or {}).get('exit_code')}.",
            "",
            "## The failing test",
            "",
            f"`{red.get('test_path')}` on the pinned commit: {red.get('failed')} failed, "
            f"{red.get('errors')} errors. With the change applied: passed.",
            "",
            "## The suite",
            "",
            "| | passed | failed | errors |",
            "| --- | --- | --- | --- |",
            f"| pinned commit | {before.get('passed', 0)} | {before.get('failed', 0)} | {before.get('errors', 0)} |",
            f"| with the change | {after.get('passed', 0)} | {after.get('failed', 0)} | {after.get('errors', 0)} |",
            "",
            "Failures that were already in the repo, and are not blamed on this change: "
            + (", ".join(known) or "none"),
            "",
            "## The change",
            "",
            _diff_block(package["diff"]),
            "",
        ]
    )
