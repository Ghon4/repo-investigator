"""S5 Fix: the smallest change that turns the red test green, inside the diff cap."""

from __future__ import annotations

import difflib
import subprocess
from pathlib import Path

FIX_SCHEMA = {
    "type": "object",
    "required": ["files", "rationale"],
    "properties": {
        "files": {
            "type": "array",
            "minItems": 1,
            "maxItems": 3,
            "items": {
                "type": "object",
                "required": ["path", "content"],
                "properties": {
                    "path": {"type": "string", "minLength": 3},
                    "content": {"type": "string", "minLength": 10},
                },
            },
        },
        "rationale": {"type": "string", "minLength": 30},
    },
}

SYSTEM = (
    "You fix one defect with the smallest possible change. Return the complete new content of each "
    "file you change, and nothing else: no new dependencies, no reformatting, no renaming, no drive-by "
    "cleanups, no changes to tests. The failing test must pass and the rest of the suite must not get "
    "worse. Forty changed lines across three files at most. If the smallest correct fix is bigger than "
    "that, say so in the rationale and return no files."
)


def build_fix(model, candidate, test_path: str, test_content: str, files: dict[str, str]) -> tuple[dict, dict]:
    packed = "\n\n".join(f"--- {path} ---\n{text}" for path, text in files.items())
    user = (
        f"Candidate: {candidate.title}\nWhat is wrong: {candidate.summary}\n"
        f"Correct behaviour: {candidate.correct}\n\n"
        f"The failing test at {test_path}:\n{test_content[:4000]}\n\n"
        f"The code it fails on:\n{packed[:20000]}"
    )
    data, reply = model.complete_json("s5", SYSTEM, user, FIX_SCHEMA)
    return data, {"usage": reply.usage.to_dict()}


def read_files(root: Path, paths: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for path in paths:
        target = Path(root) / path
        if target.is_file():
            found[path] = target.read_text(encoding="utf-8", errors="replace")
    return found


def test_edits(changes: dict[str, str], test_path: str) -> list[str]:
    """Changes a fix may never make: the failing test itself, or anything next to it."""
    target = test_path.strip().lstrip("/")
    return [path for path in changes if path.strip().lstrip("/") == target]


def make_patch(root: Path, changes: dict[str, str]) -> str:
    """A unified diff of the change, before anything is written."""
    chunks: list[str] = []
    for path, new_content in changes.items():
        target = Path(root) / path
        old_content = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
        diff = difflib.unified_diff(
            old_content.splitlines(keepends=True),
            new_content.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
        chunks.append("".join(diff))
    return "".join(chunks)


def apply_changes(root: Path, changes: dict[str, str], *, allowed: set[str] | None = None) -> list[str]:
    """Write the new contents. Only files that already exist may change."""
    touched: list[str] = []
    for path, content in changes.items():
        if allowed is not None and path not in allowed:
            continue
        target = Path(root) / path
        if not target.is_file():
            continue
        target.write_text(content, encoding="utf-8")
        touched.append(path)
    return touched


def apply_patch(root: Path, patch: str) -> dict:
    result = subprocess.run(
        ["git", "apply", "--whitespace=nowarn", "-"],
        cwd=str(root), input=patch, capture_output=True, text=True,
    )
    return {"ok": result.returncode == 0, "stderr": (result.stderr or "")[:600]}


def revert(root: Path, paths: list[str]) -> None:
    if not paths:
        return
    subprocess.run(["git", "checkout", "--", *paths], cwd=str(root), capture_output=True, text=True)


def changed_lines(root: Path) -> dict:
    result = subprocess.run(
        ["git", "diff", "--numstat"], cwd=str(root), capture_output=True, text=True
    )
    files: list[str] = []
    changed = 0
    for line in (result.stdout or "").splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            added, removed, path = parts
            files.append(path)
            changed += (int(added) if added.isdigit() else 0) + (int(removed) if removed.isdigit() else 0)
    return {"files": files, "changed_lines": changed}
