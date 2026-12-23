"""The diff cap: forty changed lines across three files, checked before a patch may continue."""

from __future__ import annotations

import re

MAX_LINES = 40
MAX_FILES = 3


def parse_patch(patch: str) -> dict:
    files: list[str] = []
    added = 0
    removed = 0
    for line in (patch or "").splitlines():
        if line.startswith("+++ ") or line.startswith("--- "):
            name = line[4:].strip()
            if name.startswith("b/") or name.startswith("a/"):
                name = name[2:]
            if name != "/dev/null" and name not in files and line.startswith("+++ "):
                files.append(name)
        elif line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    return {"files": files, "added": added, "removed": removed, "changed": added + removed}


def check(patch: str, *, max_lines: int = MAX_LINES, max_files: int = MAX_FILES) -> dict:
    parsed = parse_patch(patch)
    problems = []
    if not parsed["files"]:
        problems.append("the patch touches no file")
    if len(parsed["files"]) > max_files:
        problems.append(f"{len(parsed['files'])} files, over the cap of {max_files}")
    if parsed["changed"] > max_lines:
        problems.append(f"{parsed['changed']} changed lines, over the cap of {max_lines}")
    if not re.search(r"^\+", patch or "", flags=re.MULTILINE):
        problems.append("the patch adds nothing")
    return {
        "ok": not problems,
        "problems": problems,
        "files": parsed["files"],
        "changed_lines": parsed["changed"],
        "cap": {"lines": max_lines, "files": max_files},
    }
