"""S2 Pick: candidates, the defect bar as code, and the one-page hypothesis."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict

from .model.base import Message

STYLE_WORDS = (
    "typo", "formatting", "reformat", "whitespace", "lint", "style", "rename",
    "docstring wording", "comment", "unused import", "dead code",
)
DOC_ONLY = (".md", ".rst", ".txt")
MANIFESTS = (
    "pyproject.toml", "pubspec.yaml", "uv.lock", "package-lock.json", "package.json",
    "requirements.txt", "requirements-dev.txt", "poetry.lock", "setup.py", "setup.cfg",
)
COMMAND_WORDS = ("pytest", "python", "dart", "flutter", "uv run", "npm", "curl", "make", "node")

ISSUE_SCHEMA = {
    "type": "object",
    "required": ["candidates"],
    "properties": {
        "candidates": {
            "type": "array",
            "maxItems": 6,
            "items": {
                "type": "object",
                "required": [
                    "issue_number", "title", "summary", "where", "symbols", "correct",
                    "proof", "failing_test", "est_lines", "est_files", "behaviour",
                ],
                "properties": {
                    "issue_number": {"type": "integer"},
                    "title": {"type": "string"},
                    "summary": {"type": "string", "minLength": 30},
                    "where": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                    "symbols": {"type": "array", "items": {"type": "string"}},
                    "correct": {"type": "string", "minLength": 20},
                    "proof": {"type": "string", "minLength": 20},
                    "failing_test": {"type": "string", "minLength": 5},
                    "est_lines": {"type": "integer", "minimum": 1, "maximum": 500},
                    "est_files": {"type": "integer", "minimum": 1, "maximum": 20},
                    "behaviour": {"type": "string", "enum": ["user-visible", "module-visible", "internal", "style"]},
                },
            },
        }
    },
}

CONTRADICTION_SCHEMA = {
    "type": "object",
    "required": ["candidates", "promises_checked"],
    "properties": {
        "promises_checked": {"type": "integer", "minimum": 0, "maximum": 200},
        "candidates": {
            "type": "array",
            "maxItems": 4,
            "items": {
                "type": "object",
                "required": [
                    "title", "summary", "where", "symbols", "correct", "proof",
                    "failing_test", "est_lines", "est_files", "behaviour", "promise",
                ],
                "properties": {
                    "title": {"type": "string"},
                    "summary": {"type": "string", "minLength": 30},
                    "where": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                    "symbols": {"type": "array", "items": {"type": "string"}},
                    "correct": {"type": "string", "minLength": 20},
                    "proof": {"type": "string", "minLength": 20},
                    "failing_test": {"type": "string", "minLength": 5},
                    "est_lines": {"type": "integer", "minimum": 1, "maximum": 500},
                    "est_files": {"type": "integer", "minimum": 1, "maximum": 20},
                    "behaviour": {"type": "string", "enum": ["user-visible", "module-visible", "internal", "style"]},
                    "promise": {"type": "string", "minLength": 10},
                },
            },
        }
    },
}

ISSUE_SYSTEM = (
    "You are reading the open issues of a repository and the map of its code. "
    "Pick only issues that name a bug: a wrong behaviour with steps, a trace, or a wrong output. "
    "Not feature requests, not questions, not style. For each one, say what is wrong, the exact "
    "files and symbols involved, what the correct behaviour is, how it would be reproduced offline "
    "in under a minute, the test that would fail, and how many lines and files the smallest fix touches. "
    "Use only paths and symbols that appear in the material. If no issue is a bug, return an empty list."
)

CONTRADICTION_SYSTEM = (
    "You are comparing what a repository promises with what its code does. The promises are in the "
    "README and in docstrings; the code is summarised by the module and symbol index. Report only "
    "places where a promise and the code disagree in a way a caller can see: a documented behaviour "
    "that the code does not implement, a documented default that differs, a docstring that describes "
    "a different result. Not style, not missing features, not unclear wording. Use only paths and "
    "symbols from the material, and quote the promise. Also say how many promises you actually compared. "
    "If there is no real contradiction, return an empty list."
)


@dataclass
class Candidate:
    id: str
    source: str
    title: str
    summary: str
    where: list[str]
    symbols: list[str]
    correct: str
    proof: str
    failing_test: str
    est_lines: int
    est_files: int
    behaviour: str
    evidence: dict = field(default_factory=dict)
    bar: dict = field(default_factory=dict)
    verdict: str = "pending"

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def reason(self) -> str:
        failed = [f"{name}: {rule['reason']}" for name, rule in self.bar.items() if not rule["ok"]]
        return "; ".join(failed)


def from_issue(data: dict, index: int) -> Candidate:
    return Candidate(
        id=f"issue-{data.get('issue_number', index)}",
        source="issue",
        title=data["title"],
        summary=data["summary"],
        where=list(data["where"]),
        symbols=list(data.get("symbols") or []),
        correct=data["correct"],
        proof=data["proof"],
        failing_test=data["failing_test"],
        est_lines=int(data["est_lines"]),
        est_files=int(data["est_files"]),
        behaviour=data["behaviour"],
        evidence={"issue_number": data.get("issue_number")},
    )


def from_contradiction(data: dict, index: int) -> Candidate:
    return Candidate(
        id=f"contradiction-{index}",
        source="contradiction",
        title=data["title"],
        summary=data["summary"],
        where=list(data["where"]),
        symbols=list(data.get("symbols") or []),
        correct=data["correct"],
        proof=data["proof"],
        failing_test=data["failing_test"],
        est_lines=int(data["est_lines"]),
        est_files=int(data["est_files"]),
        behaviour=data["behaviour"],
        evidence={"promise": data.get("promise", "")},
    )


def from_failing_test(test: dict, index: int) -> Candidate | None:
    """A failing test names a file; the test's own description is not a path."""
    node = test.get("test") or test.get("node_id") or ""
    path = (test.get("suite") or "").strip()
    if not path:
        path = node.split("::")[0] if "::" in node else node.split(" ")[0]
    if not path or not ("/" in path or path.endswith((".dart", ".py"))):
        return None
    # a repository may keep a test that is meant to fail; that is not a defect
    marked = f"{node} {path}".lower()
    if any(word in marked for word in ("intentional", "xfail", "expected_fail", "expected fail")):
        return None
    return Candidate(
        id=f"failing-test-{index}",
        source="failing-test",
        title=f"A test already fails on the pinned commit: {node}",
        summary=(
            f"The suite reports {node} as failing on the pinned commit, so the behaviour it "
            "asserts is broken in the repository as it stands."
        ),
        where=[path] if path else [],
        symbols=[],
        correct="The assertion in that test holds.",
        proof=f"Run `dart test {path}` (or the repository's test command on it) and read the failure of {node}.",
        failing_test=node,
        est_lines=20,
        est_files=2,
        behaviour="module-visible",
        evidence={"failure": str(test.get("error") or "")[:300]},
    )


def check_bar(candidate: Candidate, static: dict, repo_json: dict) -> dict:
    """Every rule has to hold. Each one records why it did or did not."""
    test_paths = {
        path
        for paths in (static.get("tests_to_code") or {}).values()
        for path in (paths or [])
    }
    known_paths = {module["path"] for module in static.get("modules", []) if module.get("path")}
    known_paths |= test_paths
    known_symbols = {symbol["name"] for symbol in static.get("symbols", [])}
    known_symbols |= {symbol["qualname"] for symbol in static.get("symbols", [])}
    reachable = set(static.get("reachable_modules") or [])
    module_of = {module["path"]: module["name"] for module in static.get("modules", [])}

    bar: dict[str, dict] = {}

    def rule(name: str, ok: bool, reason: str) -> None:
        bar[name] = {"ok": bool(ok), "reason": reason}

    named = [path for path in candidate.where if path in known_paths]
    missing = [path for path in candidate.where if path not in known_paths]
    rule(
        "paths_exist",
        bool(named) and not missing,
        "all named paths are in the map" if not missing else f"not in the repo: {', '.join(missing[:3])}",
    )

    suffixes = {path.rsplit(".", 1)[-1].lower() for path in candidate.where}
    docs_only = all(path.endswith(DOC_ONLY) for path in candidate.where)
    manifest_only = all(path.rsplit("/", 1)[-1] in MANIFESTS for path in candidate.where)
    style_word = next(
        (word for word in STYLE_WORDS if word in f"{candidate.title} {candidate.summary}".lower()),
        None,
    )
    behaviour_ok = (
        candidate.behaviour in ("user-visible", "module-visible")
        and not docs_only
        and not manifest_only
        and style_word is None
    )
    if docs_only:
        behaviour_reason = "documentation only"
    elif manifest_only:
        behaviour_reason = "manifest or dependency only"
    elif style_word:
        behaviour_reason = f"reads as style work ({style_word})"
    elif candidate.behaviour not in ("user-visible", "module-visible"):
        behaviour_reason = f"the change is {candidate.behaviour}, not something a caller sees"
    else:
        behaviour_reason = f"{candidate.behaviour} behaviour change"
    rule("behaviour", behaviour_ok, behaviour_reason)

    modules = [module_of[path] for path in named if path in module_of]
    tested = set((static.get("tests_to_code") or {}).keys())
    reachable_ok = any(
        module in reachable or module in tested or module.rsplit(".", 1)[0] in reachable
        for module in modules
    )
    if not reachable_ok and any(path in test_paths for path in named):
        # a failing test is its own entry point: it runs, and that is what shows the defect
        reachable_ok = True
    rule(
        "reachable",
        reachable_ok,
        "reached from an entry point or a test" if reachable_ok else "nothing reaches this module",
    )

    mentions_command = any(word in candidate.proof.lower() for word in COMMAND_WORDS)
    mentions_path = any(path in candidate.proof for path in known_paths)
    rule(
        "fast_repro",
        mentions_command or mentions_path,
        "the reproduction names a command or a file" if (mentions_command or mentions_path)
        else "the reproduction names neither a command nor a file",
    )

    small = candidate.est_lines <= 40 and candidate.est_files <= 3
    rule(
        "small_fix",
        small,
        f"{candidate.est_lines} lines across {candidate.est_files} files"
        + ("" if small else " is over the cap of 40 lines across 3 files"),
    )

    symbol_ok = not candidate.symbols or any(symbol in known_symbols for symbol in candidate.symbols)
    rule(
        "symbols_exist",
        symbol_ok,
        "the named symbols are in the index" if symbol_ok else "none of the named symbols exist",
    )

    candidate.bar = bar
    candidate.verdict = "clears" if all(item["ok"] for item in bar.values()) else "rejected"
    return bar


def triage_issues(model, issues: list[dict], static: dict, repo_json: dict) -> tuple[list[Candidate], dict]:
    if not issues:
        return [], {"status": "skipped", "reason": "no open issues"}
    packed = []
    for issue in issues[:8]:
        packed.append(
            {
                "number": issue.get("number"),
                "title": issue.get("title"),
                "labels": issue.get("labels"),
                "body": (issue.get("body") or "")[:1200],
            }
        )
    user = (
        f"Repository: {repo_json.get('repo')}\n\n"
        f"Open issues:\n{json.dumps(packed, indent=1)}\n\n"
        f"Module index:\n{_module_index(static)}\n\n"
        f"Symbol index (a sample):\n{_symbol_index(static)}"
    )
    data, reply = model.complete_json("s2", ISSUE_SYSTEM, user, ISSUE_SCHEMA)
    candidates = [from_issue(item, index) for index, item in enumerate(data.get("candidates") or [])]
    return candidates, {"status": "ran", "issues_read": len(packed), "found": len(candidates),
                        "usage": reply.usage.to_dict()}


def find_contradictions(model, static: dict, repo_json: dict, root) -> tuple[list[Candidate], dict]:
    readme = _read_head(root, ("README.md", "README.rst", "README.txt"), 120)
    if not readme:
        return [], {"status": "skipped", "reason": "no README to compare against"}
    docstrings = static.get("docstrings") or []
    excerpts = _source_excerpts(root, static, readme, docstrings)
    user = (
        f"Repository: {repo_json.get('repo')}\n\n"
        "Docstrings first: these are the concrete promises, each one attached to the code that makes it.\n"
        f"{json.dumps(docstrings[:40], indent=1)}\n\n"
        f"README (head):\n{readme}\n\n"
        f"The code behind the promises, as it is written:\n{excerpts}\n\n"
        f"Module index:\n{_module_index(static)}\n\n"
        f"Symbol index (a sample):\n{_symbol_index(static)}"
    )
    data, reply = model.complete_json("s2", CONTRADICTION_SYSTEM, user, CONTRADICTION_SCHEMA)
    candidates = [
        from_contradiction(item, index + 1) for index, item in enumerate(data.get("candidates") or [])
    ]
    checked = int(data.get("promises_checked") or 0)
    status = "ran" if candidates or checked else "ran_empty"
    return candidates, {
        "status": status,
        "reason": None if status == "ran" else "the model reported comparing no promises",
        "promises_checked": checked,
        "found": len(candidates),
        "usage": reply.usage.to_dict(),
    }


def _source_excerpts(root, static: dict, readme: str, docstrings: list, *, modules: int = 6,
                     lines: int = 40) -> str:
    """The source of the modules the promises talk about, not only their names.

    A promise can only be checked against code, so the modules named in the
    README or in a docstring are read out, and if nothing is named the largest
    non-test modules are, which is where behaviour lives.
    """
    from pathlib import Path

    candidates: list[str] = []
    mentioned = f"{readme}\n" + "\n".join(str(doc) for doc in docstrings[:40])
    for module in static.get("modules", []):
        path = module.get("path") or ""
        name = module.get("name") or ""
        if not path or not path.endswith((".dart", ".py")) or "test" in Path(path).parts:
            continue
        if name and name in mentioned:
            candidates.append(path)
    if len(candidates) < modules:
        ranked = sorted(
            (
                module
                for module in static.get("modules", [])
                if (module.get("path") or "").endswith((".dart", ".py"))
                and "test" not in Path(module.get("path") or "").parts
            ),
            key=lambda module: module.get("lines") or 0,
            reverse=True,
        )
        for module in ranked:
            path = module.get("path") or ""
            if path and path not in candidates:
                candidates.append(path)
            if len(candidates) >= modules:
                break
    chunks = []
    for path in candidates[:modules]:
        try:
            text = (Path(root) / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        head = "\n".join(text.splitlines()[:lines])
        chunks.append(f"--- {path} ---\n{head}")
    return "\n\n".join(chunks) or "none read"


def _module_index(static: dict) -> str:
    lines = []
    for module in static.get("modules", [])[:40]:
        lines.append(
            f"- {module['name']} ({module.get('path')}): {module.get('symbols')} symbols, "
            f"imported by {module.get('importers')}"
        )
    return "\n".join(lines)


def _symbol_index(static: dict) -> str:
    lines = []
    for symbol in static.get("symbols", [])[:120]:
        lines.append(f"- {symbol.get('qualname')} ({symbol.get('kind')}) in {symbol.get('path')}:{symbol.get('line')}")
    return "\n".join(lines)


def _read_head(root, names, max_lines: int) -> str:
    from pathlib import Path

    for name in names:
        path = Path(root) / name
        if path.is_file():
            return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[:max_lines])
    return ""


def hypothesis_page(candidate: Candidate, repo: str, sha: str) -> str:
    out = [
        f"# Candidate {candidate.id}: {candidate.title}",
        "",
        f"From `{repo}` at `{sha[:12]}`, source: {candidate.source}.",
        "",
        "## What is wrong",
        "",
        candidate.summary,
        "",
        "## Where it lives",
        "",
    ]
    for path in candidate.where:
        out.append(f"- `{path}`")
    if candidate.symbols:
        out.append("")
        out.append("Symbols: " + ", ".join(f"`{symbol}`" for symbol in candidate.symbols))
    out += [
        "",
        "## What the correct behaviour is",
        "",
        candidate.correct,
        "",
        "## How I would prove it",
        "",
        candidate.proof,
        "",
        "## The test that would fail",
        "",
        candidate.failing_test,
        "",
        "## The defect bar",
        "",
        "| Rule | Holds | Why |",
        "| --- | --- | --- |",
    ]
    for name, rule in candidate.bar.items():
        out.append(f"| {name} | {'yes' if rule['ok'] else 'no'} | {rule['reason']} |")
    out += [
        "",
        f"Verdict: **{candidate.verdict}**"
        + ("" if candidate.verdict == "clears" else f" ({candidate.reason})"),
        "",
        f"Estimated fix: {candidate.est_lines} lines across {candidate.est_files} files.",
        "",
    ]
    if candidate.evidence:
        out += ["## Evidence", "", "```json", json.dumps(candidate.evidence, indent=2)[:1500], "```", ""]
    return "\n".join(out)


def dedupe(candidates: list[Candidate]) -> list[Candidate]:
    seen: set[tuple] = set()
    kept = []
    for candidate in candidates:
        key = (tuple(sorted(candidate.where)), tuple(sorted(candidate.symbols)))
        if key in seen:
            continue
        seen.add(key)
        kept.append(candidate)
    return kept
