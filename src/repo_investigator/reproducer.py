"""S3 Prove: the smallest script that shows the wrong behaviour, and the runs that judge it."""

from __future__ import annotations

import json
import os
import urllib.request
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

TIMEOUT_SECONDS = 60
MAX_LINES = 200

FORBIDDEN = {
    "network": ("requests.", "urllib.request", "http.client", "socket.", "HttpClient", "dart:io' show HttpClient"),
    "writes_outside": ("/etc/", "/usr/", "C:\\\\", "~/."),
    "secrets": ("GITHUB_TOKEN", "GEMINI_API_KEY", "DATABASE_URL", "API_KEY"),
}

SCRIPT_SCHEMA = {
    "type": "object",
    "required": ["language", "script", "marker", "explanation"],
    "properties": {
        "language": {"type": "string", "enum": ["python", "dart"]},
        "script": {"type": "string", "minLength": 80},
        "marker": {"type": "string", "minLength": 4, "maxLength": 60},
        "explanation": {"type": "string", "minLength": 30},
    },
}

SYSTEM = (
    "You write the smallest standalone script that shows one wrong behaviour in a repository. "
    "The script imports the repository's own code, calls the public path the candidate names, and "
    "checks the behaviour the candidate says is wrong. When the wrong behaviour is present the script "
    "must exit non-zero and print a line containing the marker you choose; when the behaviour is "
    "correct it must exit 0. No network, no files outside the working directory, no environment "
    "secrets, no test framework, no arguments. Keep it under 60 lines. Use only the API the excerpts show."
)


@dataclass
class Run:
    ok: bool
    exit_code: int | None
    seconds: float
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    skipped_reason: str | None = None

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "exit_code": self.exit_code,
            "seconds": round(self.seconds, 2),
            "stdout": self.stdout[-4000:],
            "stderr": self.stderr[-2000:],
            "timed_out": self.timed_out,
            "skipped_reason": self.skipped_reason,
        }


@dataclass
class Proof:
    verdict: str
    reason: str
    marker: str = ""
    pinned: Run | None = None
    comparison: Run | None = None
    comparison_ref: str = ""
    script_path: str = ""
    guard: list[str] = field(default_factory=list)
    explanation: str = ""

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "reason": self.reason,
            "marker": self.marker,
            "pinned": self.pinned.to_dict() if self.pinned else None,
            "comparison": self.comparison.to_dict() if self.comparison else None,
            "comparison_ref": self.comparison_ref,
            "script_path": self.script_path,
            "guard": self.guard,
            "explanation": self.explanation,
        }


def expected_language(candidate) -> str:
    for path in candidate.where:
        if path.endswith(".dart"):
            return "dart"
    return "python"


def build_script(model, candidate, static: dict, repo_json: dict, root: Path) -> tuple[dict, dict]:
    excerpts = _excerpts(candidate, root)
    language = expected_language(candidate)
    user = (
        f"Repository: {repo_json.get('repo')} ({', '.join(list((repo_json.get('languages') or {}))[:3])})\n"
        f"Candidate: {candidate.title}\n"
        f"What is wrong: {candidate.summary}\n"
        f"Where: {', '.join(candidate.where)}\n"
        f"Correct behaviour: {candidate.correct}\n"
        f"Proof plan: {candidate.proof}\n\n"
        f"Code excerpts:\n{excerpts}\n\n"
        f"Package name for imports: {(repo_json.get('dart') or {}).get('package') or 'see the excerpts'}\n"
        f"Write it in {language}. Print the marker when the wrong behaviour is seen."
    )
    data, reply = model.complete_json("s3", SYSTEM, user, SCRIPT_SCHEMA)
    note = {"usage": reply.usage.to_dict(), "prompt_chars": len(user), "language": language}
    if data.get("language") != language:
        data = repair_language(model, data, language)
        note["language_repaired"] = True
    return data, note


def repair_language(model, data: dict, language: str) -> dict:
    user = (
        f"The repository is {language}. Rewrite this script in {language}, keeping the same check "
        f"and the same marker:\n\n{data.get('script', '')}"
    )
    repaired, _reply = model.complete_json("s3", SYSTEM, user, SCRIPT_SCHEMA)
    return repaired


REPAIR_SYSTEM = (
    "The script you wrote did not run. Here is its output. Fix only what stops it running or makes it "
    "report the wrong thing, keeping the same marker and the same check. Answer with the corrected "
    "script in the same shape as before."
)


def repair_script(model, data: dict, output: str, candidate) -> dict:
    user = (
        f"Candidate: {candidate.title}\nThe check: {candidate.correct}\n\n"
        f"Script:\n{data['script']}\n\nOutput when run:\n{output[-3000:]}"
    )
    repaired, _reply = model.complete_json("s3", REPAIR_SYSTEM, user, SCRIPT_SCHEMA)
    return repaired


def guard_script(script: str, language: str, marker: str) -> list[str]:
    problems: list[str] = []
    lines = script.splitlines()
    if len(lines) > MAX_LINES:
        problems.append(f"{len(lines)} lines, over the {MAX_LINES} line cap")
    if marker not in script:
        problems.append("the script never prints its marker")
    for name, needles in FORBIDDEN.items():
        for needle in needles:
            if needle in script:
                problems.append(f"uses {name} ({needle})")
    if language == "python" and not re.search(r"^(import|from) ", script, re.MULTILINE):
        problems.append("the script imports nothing")
    if language == "dart" and "import 'package:" not in script:
        problems.append("the script does not import the package")
    return problems


def place_script(tree: Path, script: str, language: str, name: str) -> tuple[Path, list[str]]:
    """Put the script inside the tree so the package resolves, and say how to run it."""
    if language == "dart":
        target = tree / "tool" / f"{name}.dart"
        command = ["dart", "run", f"tool/{name}.dart"]
    else:
        target = tree / f"{name}.py"
        command = ["python", f"{name}.py"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(script, encoding="utf-8")
    return target, command


def run_script(tree: Path, command: list[str], *, execute: bool, extra_path: str | None = None) -> Run:
    if not execute:
        return Run(
            ok=False, exit_code=None, seconds=0.0,
            skipped_reason="repository code is only executed in the CI job container (D5)",
        )
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(tree),
        "LANG": "C.UTF-8",
        "PUB_CACHE": os.environ.get("PUB_CACHE", ""),
    }
    if extra_path:
        env["PYTHONPATH"] = extra_path
    started = time.monotonic()
    try:
        completed = subprocess.run(
            command, cwd=str(tree), capture_output=True, text=True,
            timeout=TIMEOUT_SECONDS, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        return Run(
            ok=False, exit_code=None, seconds=time.monotonic() - started,
            stdout=(exc.stdout or "") if isinstance(exc.stdout, str) else "",
            timed_out=True,
        )
    except FileNotFoundError as exc:
        return Run(ok=False, exit_code=None, seconds=time.monotonic() - started, stderr=str(exc))
    seconds = time.monotonic() - started
    return Run(
        ok=completed.returncode == 0,
        exit_code=completed.returncode,
        seconds=seconds,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
    )


def analyze_script(tree: Path, script_path: Path, language: str) -> Run:
    """Parse the script without running the repository's code."""
    started = time.monotonic()
    if language == "dart":
        command = ["dart", "analyze", "--format", "machine", str(script_path)]
    else:
        command = ["python", "-m", "py_compile", str(script_path)]
    try:
        completed = subprocess.run(
            command, cwd=str(tree), capture_output=True, text=True, timeout=120,
            env={"PATH": os.environ.get("PATH", ""), "HOME": str(tree)},
        )
    except FileNotFoundError as exc:
        return Run(ok=True, exit_code=0, seconds=time.monotonic() - started,
                   skipped_reason=f"no analyzer available: {exc}")
    except subprocess.TimeoutExpired:
        return Run(ok=False, exit_code=None, seconds=time.monotonic() - started, timed_out=True)
    output = (completed.stdout or "") + (completed.stderr or "")
    errors = []
    for line in output.splitlines():
        fields = line.split("|")
        if fields and fields[0] == "ERROR":
            errors.append(line)
        elif "SyntaxError" in line or "error:" in line.lower():
            errors.append(line)
    return Run(
        ok=not errors,
        exit_code=completed.returncode,
        seconds=time.monotonic() - started,
        stdout="\n".join(errors)[:3000],
        stderr="" if errors else output[-1000:],
    )


def judge(
    pinned: Run,
    comparison: Run | None,
    marker: str,
    comparison_ref: str,
    *,
    explicit: bool = False,
) -> tuple[str, str]:
    """What the two runs say. The marker is the evidence, not the exit code."""
    if pinned.skipped_reason:
        return "not_run", pinned.skipped_reason
    if pinned.timed_out:
        return "not_proven", f"the script did not finish inside {TIMEOUT_SECONDS} seconds"
    seen = marker in (pinned.stdout + pinned.stderr)
    if not seen:
        detail = "passed" if pinned.ok else f"failed with exit {pinned.exit_code}"
        return "not_proven", f"the script {detail} on the pinned commit without printing {marker}"
    if comparison is None:
        if explicit:
            return "not_proven", (
                "the wrong behaviour shows on the pinned commit, but the comparison tree "
                "named for this run never ran"
            )
        return "proven", "the wrong behaviour shows on the pinned commit; no other tree was compared"
    if comparison.skipped_reason:
        return "proven", "the wrong behaviour shows on the pinned commit; the comparison tree was not run"
    still_there = marker in (comparison.stdout + comparison.stderr)
    if still_there:
        return "proven", (
            f"the wrong behaviour shows on the pinned commit and still on {comparison_ref}, "
            "so the defect is real and not fixed there"
        )
    if explicit or comparison_ref.startswith("fix:"):
        return "proven", (
            f"the wrong behaviour shows on the pinned commit and is gone on {comparison_ref}, "
            "the tree it was compared with, so the script tells broken from fixed"
        )
    return "already_fixed", f"the wrong behaviour is gone on {comparison_ref}, so it is already fixed there"


def latest_release_ref(tree: Path) -> tuple[str | None, str]:
    """The newest release tag, else the default branch head."""
    tags = subprocess.run(
        ["git", "ls-remote", "--tags", "--refs", "origin"], cwd=str(tree),
        capture_output=True, text=True,
    ).stdout
    versions: list[tuple[tuple[int, ...], str]] = []
    for line in tags.splitlines():
        ref = line.split("\t")[-1]
        name = ref.rsplit("/", 1)[-1]
        match = re.fullmatch(r"v?(\d+(?:\.\d+)*)", name)
        if match:
            versions.append((tuple(int(part) for part in match.group(1).split(".")), name))
    if versions:
        versions.sort()
        return f"refs/tags/{versions[-1][1]}", versions[-1][1]
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(tree), capture_output=True, text=True
    ).stdout.strip()
    return (head or None), "the default branch head"


def _excerpts(candidate, root: Path) -> str:
    chunks = []
    for path in candidate.where[:3]:
        target = Path(root) / path
        if not target.is_file():
            continue
        text = target.read_text(encoding="utf-8", errors="replace").splitlines()
        limit = 400 if len(text) <= 400 else 160
        head = "\n".join(text[:limit])
        chunks.append(f"--- {path} (first {limit} of {len(text)} lines) ---\n{head}")
    return "\n\n".join(chunks)[:12000]


def resolve_sha(tree: Path, ref: str) -> str:
    """A short commit id has to become a full one before it can be fetched."""
    if not re.fullmatch(r"[0-9a-f]{7,39}", ref):
        return ref
    url = remote_url(tree)
    match = re.search(r"github\.com[:/]([^/]+)/([^/.]+?)(?:\.git)?$", url)
    if not match:
        return ref
    owner, repo = match.group(1), match.group(2)
    request = urllib.request.Request(
        f"https://api.github.com/repos/{owner}/{repo}/commits/{ref}",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "repo-investigator",
            **({"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"} if os.environ.get("GITHUB_TOKEN") else {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return payload.get("sha") or ref
    except Exception:
        return ref


def remote_url(tree: Path) -> str:
    result = subprocess.run(
        ["git", "remote", "get-url", "origin"], cwd=str(tree), capture_output=True, text=True
    )
    return result.stdout.strip()


def clone_comparison(source: Path, dest: Path, ref: str) -> None:
    """Clone one other commit. It comes from the remote: the pinned clone is shallow."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    url = remote_url(source) or str(source)
    is_sha = bool(re.fullmatch(r"[0-9a-f]{7,40}", ref))
    if is_sha:
        dest.mkdir(parents=True)
        subprocess.run(["git", "init", "-q"], cwd=str(dest), check=True, capture_output=True, text=True)
        subprocess.run(["git", "remote", "add", "origin", url], cwd=str(dest), check=True, capture_output=True, text=True)
        subprocess.run(["git", "fetch", "-q", "--depth", "1", "origin", ref], cwd=str(dest), check=True, capture_output=True, text=True)
        subprocess.run(["git", "checkout", "-q", "--detach", "FETCH_HEAD"], cwd=str(dest), check=True, capture_output=True, text=True)
    else:
        subprocess.run(
            ["git", "clone", "-q", "--depth", "1", "--branch", ref, url, str(dest)],
            check=True, capture_output=True, text=True,
        )
