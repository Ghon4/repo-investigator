"""S1 Map: a static pass over the code, then a reading pass over what it found."""

from __future__ import annotations

import hashlib
import json
import re
import sys
import traceback
from collections import defaultdict
from pathlib import Path, PurePosixPath

from .. import detect, gitrepo
from ..errors import StopRun
from ..languages import adapter_for, module_name_from_path
from ..languages.dart_adapter import analyzer_report
from ..model.base import Message
from . import Context, StageOutcome

MAX_FILE_BYTES = 400_000
MAX_EXCERPT_LINES = 70
MAX_EXCERPT_FILES = 12
MAX_PACK_CHARS = 26_000

SCHEMA = {
    "type": "object",
    "required": ["purpose", "modules", "risks", "blast_radius", "confidence"],
    "properties": {
        "purpose": {"type": "string", "minLength": 40},
        "modules": {
            "type": "array",
            "minItems": 3,
            "maxItems": 6,
            "items": {
                "type": "object",
                "required": ["name", "role"],
                "properties": {
                    "name": {"type": "string"},
                    "role": {"type": "string"},
                    "paths": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "risks": {"type": "array", "minItems": 2, "items": {"type": "string"}},
        "blast_radius": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    },
}

SYSTEM = (
    "You are writing the code map of a repository for a maintainer who knows it "
    "well and will notice anything invented. Use only the material given. Do not "
    "guess at files, commands or behaviour that is not shown. Name the five main "
    "modules in plain English, say what each one does in one sentence, and point "
    "at the places where a change is most likely to break something."
)


def run(ctx: Context) -> StageOutcome:
    run = ctx.run
    repo_json = ctx.stage_json("s0", "repo")
    if not repo_json:
        raise StopRun("s1", "intake output is missing, so there is nothing to map")
    clone_dir = run.work_dir / "repo"
    files = gitrepo.tracked_files(clone_dir)

    static = build_static(clone_dir, files, repo_json)
    static_path = ctx.write_stage_json("s1", "static", static)
    outputs = [static_path]

    model_result = _reading_pass(ctx, static, repo_json, clone_dir)
    model_path = None
    if model_result is not None:
        model_path = ctx.write_stage_json("s1", "model", model_result)
        outputs.append(model_path)

    decisions = {
        "purpose": (model_result or {}).get("purpose"),
        "modules": (model_result or {}).get("modules"),
        "risks": (model_result or {}).get("risks"),
        "blast_radius": (model_result or {}).get("blast_radius"),
        "test_command": (repo_json.get("test_command") or {}).get("cmd"),
        "validation": static["validation"],
        "module_groups": [group["name"] for group in static["module_groups"]],
    }
    fingerprint = hashlib.sha256(
        json.dumps(decisions, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()

    map_json = {
        "repo": ctx.repo,
        "pinned_sha": repo_json.get("pinned_sha"),
        "static": static,
        "model": model_result,
        "decisions": decisions,
        "decisions_sha256": fingerprint,
    }
    map_path = ctx.write_stage_json("s1", "map", map_json)
    outputs.append(map_path)

    from ..report import render_map

    page = render_map(map_json, repo_json)
    outputs.append(ctx.write_stage_text("s1", "map.md", page))

    checks = {
        "files": static["files"]["total"],
        "read_by_an_adapter": static["files"]["parsed"],
        "unassigned": len(static["validation"]["unassigned"]),
        "imports_internal": static["validation"]["imports_internal"],
        "imports_unresolved": static["validation"]["imports_unresolved"],
        "test_command": (repo_json.get("test_command") or {}).get("cmd"),
        "model": "used" if model_result else "not used",
        "decisions_sha256": fingerprint[:16],
    }
    if static["validation"]["unassigned"]:
        return StageOutcome(
            status="stopped",
            reason="some files were not assigned to a module: "
            + ", ".join(static["validation"]["unassigned"][:5]),
            outputs=outputs,
            checks=checks,
        )
    if model_result is None:
        return StageOutcome(
            status="stopped",
            reason="the static map is written but the reading pass did not run",
            outputs=outputs,
            checks=checks,
        )
    return StageOutcome(status="done", outputs=outputs, checks=checks)


def build_static(root: Path, files: list[str], repo_json: dict) -> dict:
    parsed_files = []
    parse_failures = []
    unsupported: dict[str, int] = defaultdict(int)
    code_files = [rel for rel in files if detect.is_code(rel)]

    for rel in code_files:
        suffix = PurePosixPath(rel).suffix.lower()
        if suffix not in detect.TEXT_SUFFIXES:
            continue
        path = root / rel
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        adapter = adapter_for(rel, detect.LANGUAGE_BY_SUFFIX.get(suffix))
        parsed = adapter.parse(rel, text)
        if parsed.confidence == "none":
            unsupported[parsed.language] += 1
        elif not parsed.ok:
            parse_failures.append({"path": rel, "error": parsed.error})
        parsed_files.append(parsed)

    read_files = [parsed for parsed in parsed_files if parsed.confidence != "none"]
    known_modules = {parsed.module for parsed in read_files}
    dart_package = (repo_json.get("dart") or {}).get("package")
    internal_prefixes = {module.split(".")[0] for module in known_modules}
    importers: dict[str, set[str]] = defaultdict(set)
    internal_edges: dict[str, set[str]] = defaultdict(set)
    counts = {"internal": 0, "external": 0, "stdlib": 0, "unresolved": 0}

    for parsed in read_files:
        package = _package_of(parsed)
        for ref in parsed.imports:
            resolved = _resolve(
                ref, package, known_modules, internal_prefixes, dart_package
            )
            ref.kind = resolved[0]
            ref.module = resolved[1]
            counts[ref.kind] = counts.get(ref.kind, 0) + 1
            if ref.kind == "internal" and ref.module and ref.module != parsed.module:
                importers[ref.module].add(parsed.module)
                internal_edges[parsed.module].add(ref.module)

    modules = []
    groups: dict[str, dict] = defaultdict(lambda: {"files": 0, "lines": 0, "symbols": 0, "tests": 0})
    for parsed in read_files:
        entry = modules_by_name(modules, parsed.module)
        entry["files"] += 1
        entry["lines"] += parsed.lines
        entry["symbols"] += len(parsed.symbols)
        entry["language"] = parsed.language
        entry["is_test"] = parsed.is_test
        entry["path"] = parsed.path
        group_name = "<root>" if parsed.module == "<root>" else parsed.module.split(".")[0]
        group = groups[group_name]
        group["files"] += 1
        group["lines"] += parsed.lines
        if parsed.is_test:
            group["tests"] += 1

    for entry in modules:
        entry["importers"] = len(importers.get(entry["name"], ()))

    module_groups = []
    for name, group in sorted(groups.items(), key=lambda item: -item[1]["files"]):
        inside = {
            entry["name"]
            for entry in modules
            if entry["name"] == name or entry["name"].startswith(name + ".")
        }
        importers_of_group = {
            source
            for source, targets in internal_edges.items()
            if source not in inside and any(target in inside for target in targets)
        }
        module_groups.append(
            {
                "name": name,
                "files": group["files"],
                "lines": group["lines"],
                "tests": group["tests"],
                "imported_by": len(importers_of_group),
            }
        )

    entry_points = _entry_points(root, read_files)
    symbols_index: list[dict] = []
    for parsed in read_files:
        for symbol in parsed.symbols:
            if len(symbols_index) >= 4000:
                break
            symbols_index.append(
                {
                    "name": symbol.name,
                    "qualname": symbol.qualname,
                    "kind": symbol.kind,
                    "module": parsed.module,
                    "path": parsed.path,
                    "line": symbol.line,
                }
            )
    docstrings = [
        {"path": parsed.path, "text": text}
        for parsed in read_files
        for text in parsed.docstrings
    ][:80]
    test_map = {}
    tests_to_code: dict[str, list[str]] = defaultdict(list)
    for parsed in read_files:
        if not parsed.is_test:
            continue
        targets = sorted(
            {
                ref.module
                for ref in parsed.imports
                if ref.kind == "internal" and ref.module and not ref.module.startswith("tests")
            }
        )
        test_map[parsed.path] = targets
        for target in targets:
            tests_to_code[target].append(parsed.path)

    unassigned = [parsed.path for parsed in parsed_files if not parsed.module]
    validation = {
        "unassigned": unassigned,
        "imports_internal": counts["internal"],
        "imports_external": counts["external"],
        "imports_stdlib": counts["stdlib"],
        "imports_unresolved": counts["unresolved"],
        "parse_failures": len(parse_failures),
        "test_command": (repo_json.get("test_command") or {}).get("cmd"),
    }

    reachable = _reachable_modules(entry_points, internal_edges)
    analyzer = _dart_analyzer(root, read_files)
    ranked = sorted(
        (entry for entry in modules if not entry["is_test"]),
        key=lambda entry: (-entry["importers"], -entry["symbols"]),
    )
    return {
        "files": {
            "total": len(files),
            "code": len(code_files),
            "data": len(files) - len(code_files),
            "parsed": sum(1 for parsed in parsed_files if parsed.confidence != "none"),
            "unsupported": dict(unsupported),
        },
        "modules": ranked[:200],
        "module_groups": module_groups,
        "edges": [[source, target] for source, targets in internal_edges.items() for target in sorted(targets)][:400],
        "entry_points": entry_points,
        "symbols": symbols_index,
        "docstrings": docstrings,
        "reachable_modules": sorted(reachable),
        "test_map": test_map,
        "tests_to_code": {key: sorted(set(value)) for key, value in tests_to_code.items()},
        "parse_failures": parse_failures,
        "dart_analyzer": analyzer,
        "validation": validation,
    }


def _reachable_modules(entry_points: list[dict], edges: dict[str, set[str]]) -> set[str]:
    """Everything an entry point can reach by importing."""
    starts: set[str] = set()
    for point in entry_points:
        if point.get("module"):
            starts.add(point["module"])
        path = point.get("path")
        if path:
            starts.add(module_name_from_path(path))
        detail = point.get("detail") or ""
        match = re.search(r"=\s*([\w.]+):", detail)
        if match:
            starts.add(match.group(1))
    seen = set(starts)
    queue = list(starts)
    while queue:
        current = queue.pop()
        for target in edges.get(current, ()):  # type: ignore[arg-type]
            if target not in seen:
                seen.add(target)
                queue.append(target)
    return {name for name in seen if name}


def _dart_analyzer(root: Path, read_files) -> dict:
    """The analyzer's own JSON, when the package's dependencies are resolved."""
    if not any(parsed.language == "Dart" for parsed in read_files):
        return {"status": "not_dart"}
    if not (root / ".dart_tool" / "package_config.json").exists():
        return {
            "status": "skipped",
            "reason": "dependencies are not resolved here, so the analyzer would report every import as missing",
        }
    return analyzer_report(root)


def _settle_internal(module: str | None, known: set[str]) -> tuple[str, str | None]:
    if not module:
        return "unresolved", None
    if module in known or any(name.startswith(module + ".") for name in known):
        return "internal", module
    return "unresolved", module


def _package_of(parsed) -> str:
    """The package a relative import resolves against."""
    if parsed.path.rsplit("/", 1)[-1].startswith("__init__."):
        return parsed.module
    return parsed.module.rsplit(".", 1)[0] if "." in parsed.module else ""


def modules_by_name(modules: list[dict], name: str) -> dict:
    for entry in modules:
        if entry["name"] == name:
            return entry
    entry = {"name": name, "files": 0, "lines": 0, "symbols": 0, "importers": 0}
    modules.append(entry)
    return entry


def _resolve(ref, package: str, known: set[str], prefixes: set[str], dart_package: str | None = None) -> tuple[str, str | None]:
    raw = (ref.raw or "").strip()
    if not raw:
        return "unresolved", None
    if ref.kind == "stdlib":
        return "stdlib", ref.module
    if ref.kind == "package":
        owner = (ref.names or [""])[0]
        if dart_package and owner == dart_package:
            return _settle_internal(ref.module, known)
        return "external", ref.module
    if ref.kind == "internal" and ref.module:
        return _settle_internal(ref.module, known)
    if ref.kind == "external":
        return "external", ref.module
    if raw.startswith("."):
        depth = len(raw) - len(raw.lstrip("."))
        rest = raw.lstrip(".")
        base = package.split(".") if package else []
        if depth > 1:
            base = base[: len(base) - (depth - 1)] if depth - 1 <= len(base) else []
        candidate = ".".join([*base, rest]) if rest else ".".join(base)
        candidate = candidate.strip(".")
        if candidate in known:
            return "internal", candidate
        for module in known:
            if module.startswith(candidate + "."):
                return "internal", candidate
        return "unresolved", candidate or None
    root = raw.split(".")[0]
    if raw in known:
        return "internal", raw
    if root in prefixes:
        for module in known:
            if module == root or module.startswith(root + "."):
                return "internal", raw if raw in known else root
        return "internal", root
    if root in sys.stdlib_module_names:
        return "stdlib", raw
    return "external", raw


def _entry_points(root: Path, parsed_files) -> list[dict]:
    found: list[dict] = []
    for parsed in parsed_files:
        if parsed.has_main_guard:
            found.append({"kind": "main guard", "path": parsed.path, "module": parsed.module})
        for app in parsed.app_objects:
            found.append(
                {"kind": "application object", "path": parsed.path, "detail": f"{app} in {parsed.path}"}
            )
        if parsed.path.endswith("__main__.py"):
            found.append({"kind": "package entry", "path": parsed.path, "module": parsed.module})
        if parsed.language == "Dart" and not parsed.is_test:
            if parsed.path.startswith("bin/"):
                found.append({"kind": "dart executable", "path": parsed.path, "module": parsed.module})
            if any(symbol.qualname == "main" and symbol.kind == "function" for symbol in parsed.symbols):
                found.append({"kind": "dart main", "path": parsed.path, "module": parsed.module})
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        text = pyproject.read_text(encoding="utf-8", errors="replace")
        section = re.search(r"\[project\.scripts\](.*?)(\n\[|\Z)", text, flags=re.DOTALL)
        if section:
            for line in section.group(1).strip().splitlines():
                if "=" in line:
                    name, target = line.split("=", 1)
                    found.append(
                        {
                            "kind": "console script",
                            "detail": f"{name.strip()} = {target.strip()}",
                            "command": name.strip(),
                        }
                    )
    for name in ("main.py", "app.py", "manage.py", "cli.py"):
        if (root / name).is_file():
            found.append({"kind": "root script", "path": name})
    return found[:40]


def _reading_pass(ctx: Context, static: dict, repo_json: dict, root: Path) -> dict | None:
    model = ctx.model
    if model is None:
        return None
    pack = _reading_pack(root, static, repo_json)
    try:
        data, reply = model.complete_json("s1", SYSTEM, pack, SCHEMA)
    except Exception as exc:  # the stage records the reason and stops
        ctx.write_stage_json(
            "s1",
            "model_error",
            {"error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-2000:]},
        )
        return None
    return {
        **data,
        "provider": reply.provider,
        "model": reply.model,
        "usage": reply.usage.to_dict(),
        "pack_chars": len(pack),
    }


def _reading_pack(root: Path, static: dict, repo_json: dict) -> str:
    lines: list[str] = []
    lines.append(f"Repository: {repo_json['repo']} at {repo_json.get('pinned_short')}")
    if repo_json.get("description"):
        lines.append(f"Description: {repo_json['description']}")
    languages = ", ".join(
        f"{name} {entry['pct']}%" for name, entry in list((repo_json.get("languages") or {}).items())[:4]
    )
    lines.append(f"Languages by bytes: {languages}")
    lines.append(f"Tests run with: {(repo_json.get('test_command') or {}).get('cmd')}")

    lines.append("\nModule groups (top-level packages):")
    for group in static["module_groups"][:20]:
        lines.append(
            f"- {group['name']}: {group['files']} files, {group['lines']} lines, {group['tests']} test files"
        )

    lines.append("\nMost imported modules:")
    for entry in static["modules"][:20]:
        lines.append(
            f"- {entry['name']} ({entry['path']}): imported by {entry['importers']} modules, "
            f"{entry['symbols']} symbols, {entry['lines']} lines"
        )

    if static["entry_points"]:
        lines.append("\nEntry points:")
        for point in static["entry_points"][:12]:
            detail = point.get("detail") or point.get("path") or point.get("module") or ""
            lines.append(f"- {point['kind']}: {detail}")

    readme = _read_head(root, ("README.md", "README.rst", "README.txt"), 90)
    if readme:
        lines.append("\nREADME (head):\n" + readme)

    lines.append("\nFile excerpts (head of each):")
    used = 0
    for entry in static["modules"][:MAX_EXCERPT_FILES]:
        path = entry.get("path")
        if not path:
            continue
        excerpt = _read_head(root, (path,), MAX_EXCERPT_LINES)
        if not excerpt:
            continue
        block = f"\n--- {path} ---\n{excerpt}"
        if used + len(block) > MAX_PACK_CHARS:
            break
        lines.append(block)
        used += len(block)
    return "\n".join(lines)[:MAX_PACK_CHARS]


def _read_head(root: Path, names: tuple[str, ...], max_lines: int) -> str:
    for name in names:
        path = root / name
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            return "\n".join(text.splitlines()[:max_lines])
    return ""
