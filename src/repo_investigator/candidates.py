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
                    "failing_test": {"type": "string"},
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
    "required": ["candidates", "promises_checked", "verdicts"],
    "properties": {
        "promises_checked": {"type": "integer", "minimum": 0, "maximum": 200},
        "verdicts": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["promise", "verdict", "why"],
                "properties": {
                    "promise": {"type": "string", "minLength": 10},
                    "verdict": {"type": "string", "enum": ["keeps", "breaks", "unclear"]},
                    "why": {"type": "string", "minLength": 5},
                },
            },
        },
        "candidates": {
            "type": "array",
            "maxItems": 4,
            "items": {
                "type": "object",
                "required": [
                    "title", "summary", "where", "symbols", "correct", "proof",
                    "est_lines", "est_files", "behaviour", "promise",
                ],
                "properties": {
                    "title": {"type": "string"},
                    "summary": {"type": "string", "minLength": 30},
                    "where": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                    "symbols": {"type": "array", "items": {"type": "string"}},
                    "correct": {"type": "string", "minLength": 20},
                    "proof": {"type": "string", "minLength": 20},
                    "failing_test": {"type": "string"},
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
    "You are checking what a repository promises against what its code does. The promises are in the "
    "README and in docstrings; the code behind them is given as source. Work through the promises one "
    "at a time: for each one, find the code that is supposed to keep it and read what that code "
    "actually does. Report a promise only when the code plainly does something else: a documented "
    "behaviour the code does not implement, a documented default that differs, a docstring that "
    "describes a different result. Not style, not missing features, not unclear wording. Use only "
    "paths and symbols from the material and quote the promise in the candidate. "
    "promises_checked is the number of promises you worked through, and it must count every promise "
    "you read the code for. Return an empty list only after working through the promises: an empty "
    "list says the code keeps every promise you checked. In verdicts, give one entry per promise you "
    "worked through, saying keeps, breaks or unclear and one line of why, quoting the promise. A "
    "promise you did not read the code for is not a promise you checked."
)


PROMISE_SCHEMA = {
    "type": "object",
    "required": ["promise", "verdict", "why"],
    "properties": {
        "promise": {"type": "string", "minLength": 5},
        "verdict": {"type": "string", "enum": ["keeps", "breaks", "unclear"]},
        "why": {"type": "string", "minLength": 5},
        "candidate": {
            "type": ["object", "null"],
            "required": ["title", "summary", "where", "symbols", "correct", "proof",
                         "est_lines", "est_files", "behaviour"],
            "properties": {
                "title": {"type": "string"},
                "summary": {"type": "string", "minLength": 30},
                "where": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                "symbols": {"type": "array", "items": {"type": "string"}},
                "correct": {"type": "string", "minLength": 20},
                "proof": {"type": "string", "minLength": 20},
                "est_lines": {"type": "integer", "minimum": 1, "maximum": 500},
                "est_files": {"type": "integer", "minimum": 1, "maximum": 20},
                "behaviour": {"type": "string", "enum": ["user-visible", "module-visible", "internal", "style"]},
            },
        },
    },
}

PROMISE_SYSTEM = (
    "You are checking one promise a repository makes against the code that is supposed to keep it. "
    "Read the code and decide: does it do what the promise says? Answer keeps when it does, breaks "
    "when it plainly does something else, unclear when the code shown cannot settle it. If it breaks, "
    "fill candidate: the wrong behaviour, the files and symbols to change, the correct behaviour, how "
    "to reproduce it in under a minute, and the size of the smallest fix. Use only paths and symbols "
    "from the material."
)


DISAGREEMENT_SCHEMA = {
    "type": "object",
    "required": ["module", "found", "why"],
    "properties": {
        "module": {"type": "string"},
        "found": {"type": "boolean"},
        "why": {"type": "string", "minLength": 10},
        "candidate": {
            "type": ["object", "null"],
            "required": ["title", "summary", "where", "symbols", "correct", "proof",
                         "est_lines", "est_files", "behaviour"],
            "properties": {
                "title": {"type": "string"},
                "summary": {"type": "string", "minLength": 30},
                "where": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                "symbols": {"type": "array", "items": {"type": "string"}},
                "correct": {"type": "string", "minLength": 20},
                "proof": {"type": "string", "minLength": 20},
                "est_lines": {"type": "integer", "minimum": 1, "maximum": 500},
                "est_files": {"type": "integer", "minimum": 1, "maximum": 20},
                "behaviour": {"type": "string", "enum": ["user-visible", "module-visible", "internal", "style"]},
            },
        },
    },
}

DISAGREEMENT_SYSTEM = (
    "You are reading one module of a repository and looking for a single defect of one kind: two "
    "paths that should agree and do not. The value computed twice by different routes; the guard "
    "applied on one path and not on its sibling; the derived quantity that disagrees with the thing "
    "it derives from; the same rule implemented twice with different edge cases. Point at both "
    "places in this code by name. Report nothing you cannot show in the code given: no style, no "
    "missing feature, no guess about another file. If the module keeps its own rules, say found "
    "false and why. If it does not, fill candidate with what disagrees, the files and symbols to "
    "change, the behaviour that should hold, how to reproduce it with one command in under a "
    "minute, and the size of the smallest fix."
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
        failing_test=data.get("failing_test") or "",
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
        failing_test=data.get("failing_test") or "",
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


def find_contradictions(model, static: dict, repo_json: dict, root, *, limit: int = 12) -> tuple[list[Candidate], dict]:
    """Check promises one at a time, against the code that should keep them.

    One call for every promise let a small model answer "nothing" without
    reading anything, so each promise is its own question with its own code.
    """
    readme = _read_head(root, ("README.md", "README.rst", "README.txt"), 120)
    if not readme:
        return [], {"status": "skipped", "reason": "no README to compare against"}
    promises = _promises(static, readme)[:limit]
    if not promises:
        return [], {"status": "ran_empty", "reason": "no concrete promise was found to check",
                    "promises_checked": 0, "found": 0}
    excerpts = _excerpt_map(root, static, readme, static.get("docstrings") or [])
    candidates: list[Candidate] = []
    checked = 0
    verdicts = {"keeps": 0, "breaks": 0, "unclear": 0}
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    for promise in promises:
        code = _code_for(promise, static, excerpts)
        if not code:
            continue
        user = (
            f"Repository: {repo_json.get('repo')}\n\n"
            f"The promise, from {promise['where']}:\n{promise['text']}\n\n"
            f"The code that should keep it:\n{code}\n\n"
            f"Module index:\n{_module_index(static)}\n\n"
            f"Symbol index (a sample):\n{_symbol_index(static)}"
        )
        data, reply = model.complete_json("s2", PROMISE_SYSTEM, user, PROMISE_SCHEMA)
        checked += 1
        for key in usage:
            usage[key] += int((reply.usage.to_dict() or {}).get(key) or 0)
        verdict = data.get("verdict") or "unclear"
        verdicts[verdict] = verdicts.get(verdict, 0) + 1
        found = data.get("candidate")
        if verdict == "breaks" and isinstance(found, dict) and found.get("where"):
            candidates.append(from_contradiction({**found, "promise": promise["text"]}, len(candidates) + 1))
    status = "ran" if checked else "ran_empty"
    return candidates, {
        "status": status,
        "reason": None if checked else "no promise could be matched to code",
        "promises_checked": checked,
        "keeps": verdicts.get("keeps", 0),
        "breaks": verdicts.get("breaks", 0),
        "unclear": verdicts.get("unclear", 0),
        "found": len(candidates),
        "usage": usage,
    }


def find_disagreements(model, static: dict, repo_json: dict, root, *, limit: int = 12) -> tuple[list[Candidate], dict]:
    """Look for two paths that should agree and do not.

    This is the source for a defect that no issue reports, no test catches and
    no document promises against: the code contradicting itself.

    A module on its own is a weak question. "Does this file disagree with
    itself" is answered no even when the file holds the defect, and the answer
    the model gave back was usually a duplicated loop, which is look-alike code
    and not a disagreement. Each module is therefore shown with its public entry
    points and with the importing modules whose lines use them, so the question
    is whether a caller and the code it calls agree about what should happen.
    """
    from pathlib import Path

    readme = _read_head(root, ("README.md", "README.rst", "README.txt"), 40)
    excerpts = _excerpt_map(root, static, readme, static.get("docstrings") or [],
                            modules=limit, lines=200, rank="symbols")
    if not excerpts:
        return [], {"status": "skipped", "reason": "no source to read"}
    callers = _caller_excerpts(root, static, excerpts)
    candidates: list[Candidate] = []
    checked = 0
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    for path, body in excerpts.items():
        entry_points = [
            f"- {symbol.get('qualname')} ({symbol.get('kind')}) at line {symbol.get('line')}"
            for symbol in static.get("symbols", [])
            if symbol.get("path") == path and not str(symbol.get("qualname") or "").startswith("_")
        ]
        user = (
            f"Repository: {repo_json.get('repo')}\n\n"
            f"Module: {path}\n\n{body}\n\n"
            f"Its public entry points:\n"
            + ("\n".join(entry_points) if entry_points else "none")
            + "\n\nModules that import it, and the lines there that use those entry points:\n"
            + (callers.get(path) or "none")
        )
        data, reply = model.complete_json("s2", DISAGREEMENT_SYSTEM, user, DISAGREEMENT_SCHEMA)
        checked += 1
        for key in usage:
            usage[key] += int((reply.usage.to_dict() or {}).get(key) or 0)
        found = data.get("candidate")
        if data.get("found") and isinstance(found, dict) and found.get("where"):
            candidate = from_contradiction({**found, "promise": data.get("why") or ""}, len(candidates) + 1)
            candidate.source = "disagreement"
            candidate.id = f"disagreement-{len(candidates) + 1}"
            candidates.append(candidate)
    return candidates, {
        "status": "ran" if checked else "skipped",
        "modules_read": checked,
        "modules": list(excerpts),
        "callers_shown": sum(1 for path in excerpts if callers.get(path)),
        "found": len(candidates),
        "usage": usage,
    }


def _caller_excerpts(root, static: dict, excerpts: dict[str, str], *,
                     per_module: int = 3, lines: int = 60) -> dict[str, str]:
    """The lines in importing modules that use a module's public names.

    The map holds module-to-module import edges, so an importing module is a
    caller. Only the lines that name one of the module's public symbols are
    shown, which keeps the question about behaviour rather than about imports.
    """
    from pathlib import Path

    path_of = {module.get("module"): module.get("path") for module in static.get("modules") or []}
    importers: dict[str, list[str]] = {}
    for edge in static.get("edges") or []:
        if not isinstance(edge, (list, tuple)) or len(edge) != 2:
            continue
        source, target = edge
        importers.setdefault(target, []).append(source)
    module_of = {module.get("path"): module.get("module") for module in static.get("modules") or []}
    out: dict[str, str] = {}
    for path in excerpts:
        names = [
            str(symbol.get("name"))
            for symbol in static.get("symbols", [])
            if symbol.get("path") == path
            and symbol.get("name")
            and not str(symbol.get("qualname") or "").startswith("_")
        ]
        if not names:
            continue
        chunks: list[str] = []
        for source in importers.get(module_of.get(path), [])[:per_module]:
            source_path = path_of.get(source)
            if not source_path or source_path == path:
                continue
            try:
                text = (Path(root) / source_path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            hits = [line for line in text.splitlines() if any(name in line for name in names)]
            if hits:
                chunks.append(f"{source_path}:\n" + "\n".join(hits[:lines]))
        if chunks:
            out[path] = "\n\n".join(chunks)
    return out


def _promises(static: dict, readme: str) -> list[dict]:
    """The concrete promises a reader would hold the code to, most checkable first.

    A promise that names a symbol in the index can be checked against the code
    that defines it, so those come before the ones that only describe a feature.
    """
    found: list[dict] = []
    for doc in static.get("docstrings") or []:
        text = str(doc.get("text") or "")
        if len(text) >= 25:
            found.append({"text": text, "where": doc.get("path") or "a docstring"})
    for line in readme.splitlines():
        stripped = line.strip().lstrip("-*").strip()
        if len(stripped) < 30:
            continue
        lowered = stripped.lower()
        if any(word in lowered for word in (" will ", " always ", " never ", " returns ", " every ", " by default")):
            found.append({"text": stripped, "where": "the README"})
    names = {symbol.get("name") for symbol in static.get("symbols", []) if symbol.get("name")}
    found.sort(key=lambda promise: 0 if any(name and name in promise["text"] for name in names) else 1)
    return found


def _excerpt_map(root, static: dict, readme: str, docstrings: list, *, modules: int = 6,
                  lines: int = 60, rank: str = "mentions") -> dict[str, str]:
    """Source of the modules worth reading, keyed by path.

    With rank="symbols" the modules that define the most behaviour come first,
    which is what a search for two paths that should agree needs; a barrel file
    that only re-exports is worth nothing there however often the README names it.
    """
    from pathlib import Path

    symbol_count: dict[str, int] = {}
    for symbol in static.get("symbols", []):
        path = symbol.get("path") or ""
        if path:
            symbol_count[path] = symbol_count.get(path, 0) + 1
    mentioned = f"{readme}\n" + "\n".join(str(doc) for doc in docstrings[:40])
    chosen: list[str] = []
    if rank == "mentions":
        for module in static.get("modules", []):
            path = module.get("path") or ""
            name = module.get("name") or ""
            if not path or not path.endswith((".dart", ".py")) or "test" in Path(path).parts:
                continue
            if name and name in mentioned:
                chosen.append(path)
    if len(chosen) < modules:
        ranked = sorted(
            (module for module in static.get("modules", [])
             if (module.get("path") or "").endswith((".dart", ".py"))
             and "test" not in Path(module.get("path") or "").parts
             and (rank != "symbols" or symbol_count.get(module.get("path") or "", 0) > 0)),
            key=lambda module: (
                symbol_count.get(module.get("path") or "", 0) if rank == "symbols" else 0,
                module.get("lines") or 0,
            ),
            reverse=True,
        )
        for module in ranked:
            path = module.get("path") or ""
            if path and path not in chosen:
                chosen.append(path)
            if len(chosen) >= modules:
                break
    excerpts: dict[str, str] = {}
    for path in chosen[:modules]:
        try:
            text = (Path(root) / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        excerpts[path] = "\n".join(text.splitlines()[:lines])
    return excerpts


def _code_for(promise: dict, static: dict, excerpts: dict[str, str]) -> str:
    """The excerpt most likely to hold the code behind this promise."""
    text = f"{promise.get('text')} {promise.get('where')}"
    best = None
    for path, body in excerpts.items():
        stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        if stem and stem in text:
            return f"--- {path} ---\n{body}"
        for symbol in static.get("symbols", []):
            if symbol.get("path") == path and symbol.get("name") and symbol["name"] in text:
                best = path
    if best:
        return f"--- {best} ---\n{excerpts[best]}"
    if excerpts:
        first = next(iter(excerpts))
        return f"--- {first} ---\n{excerpts[first]}"
    return ""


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
