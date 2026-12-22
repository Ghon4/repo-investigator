"""Git work on a clone: pin a commit, read history, measure the tree."""

from __future__ import annotations

import subprocess
from pathlib import Path

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "env", "build", "dist", ".dart_tool",
    ".idea", ".vscode", "__pycache__", ".pytest_cache", "target", ".next", "coverage",
    ".mypy_cache", ".ruff_cache", ".tox", "vendor", "Pods",
}


class GitError(Exception):
    pass


def git(args: list[str], cwd: Path, *, check: bool = True) -> str:
    result = subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True
    )
    if check and result.returncode != 0:
        raise GitError(
            f"git {' '.join(args)} failed in {cwd}: "
            f"{(result.stderr or result.stdout).strip()[:400]}"
        )
    return result.stdout


def remote_head(url: str) -> str | None:
    result = subprocess.run(
        ["git", "ls-remote", url, "HEAD"], capture_output=True, text=True
    )
    if result.returncode != 0:
        return None
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == "HEAD":
            return parts[0]
    return None


def clone_pinned(dest: Path, url: str, sha: str | None, branch: str | None = None) -> str:
    """Clone one commit. Shallow when the server allows fetching a sha."""
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise GitError(f"{dest} is not empty")
    dest.mkdir(parents=True, exist_ok=True)
    git(["init", "-q"], dest)
    try:
        git(["remote", "add", "origin", url], dest)
    except GitError:
        git(["remote", "set-url", "origin", url], dest)
    if sha:
        try:
            git(["fetch", "-q", "--depth", "1", "origin", sha], dest)
            git(["checkout", "-q", "--detach", sha], dest)
            return head_sha(dest)
        except GitError:
            pass
    ref = branch or "HEAD"
    git(["fetch", "-q", "--depth", "60", "origin", ref], dest)
    git(["checkout", "-q", "--detach", sha or "FETCH_HEAD"], dest)
    return head_sha(dest)


def deepen(repo: Path, commits: int = 60) -> None:
    """Fetch more history so the commit subjects are a real sample."""
    git(["fetch", "-q", f"--deepen={commits}", "origin"], repo, check=False)


def head_sha(repo: Path) -> str:
    return git(["rev-parse", "HEAD"], repo).strip()


def commit_subjects(repo: Path, limit: int = 50) -> list[str]:
    out = git(["log", f"-{limit}", "--no-merges", "--format=%s"], repo, check=False)
    return [line.strip() for line in out.splitlines() if line.strip()]


def tracked_files(repo: Path) -> list[str]:
    out = git(["ls-files"], repo, check=False)
    if out.strip():
        return [line for line in out.splitlines() if line.strip()]
    return [str(p.relative_to(repo)) for p in walk_files(repo)]


def walk_files(repo: Path):
    for path in sorted(repo.rglob("*")):
        if path.is_dir():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(repo).parts):
            continue
        yield path


def tree_stats(repo: Path) -> dict:
    files = 0
    total = 0
    for path in walk_files(repo):
        try:
            size = path.stat().st_size
        except OSError:
            continue
        files += 1
        total += size
    return {"files": files, "bytes": total, "mb": round(total / 1_048_576, 1)}


def is_clean(repo: Path) -> bool:
    out = git(["status", "--porcelain"], repo, check=False)
    return not out.strip()


def reset_hard(repo: Path, sha: str) -> None:
    git(["checkout", "-q", "--detach", sha], repo)
    git(["reset", "-q", "--hard", sha], repo)
