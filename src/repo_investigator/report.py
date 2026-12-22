"""Renders the page a person reads: map.md."""

from __future__ import annotations

import time


def render_map(map_json: dict, repo_json: dict) -> str:
    static = map_json.get("static") or {}
    model = map_json.get("model") or {}
    validation = static.get("validation") or {}
    files = static.get("files") or {}
    test_command = (repo_json.get("test_command") or {})

    out: list[str] = []
    out.append(f"# Map: {map_json.get('repo')} @ {str(map_json.get('pinned_sha'))[:12]}")
    out.append("")
    out.append(
        f"Stage S1, {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}. "
        f"Pinned commit {str(map_json.get('pinned_sha'))[:12]}. "
        f"Decisions fingerprint `{str(map_json.get('decisions_sha256'))[:16]}`."
    )
    out.append("")

    out.append("## What it is")
    out.append("")
    out.append(model.get("purpose") or "_The reading pass did not run, so there is no plain-English summary._")
    out.append("")

    out.append("## The main modules")
    out.append("")
    if model.get("modules"):
        out.append("| Module | What it does | Where it lives |")
        out.append("| --- | --- | --- |")
        for module in model["modules"]:
            paths = ", ".join(f"`{path}`" for path in (module.get("paths") or [])[:3])
            out.append(f"| {module.get('name')} | {module.get('role')} | {paths or 'not named'} |")
    else:
        out.append("_Not written: the reading pass did not run._")
    out.append("")

    out.append("## Module groups from the static pass")
    out.append("")
    out.append("| Group | Files | Lines | Test files | Imported by |")
    out.append("| --- | --- | --- | --- | --- |")
    for group in (static.get("module_groups") or [])[:12]:
        out.append(
            f"| `{group['name']}` | {group['files']} | {group['lines']} | "
            f"{group['tests']} | {group['imported_by']} |"
        )
    out.append("")

    if static.get("entry_points"):
        out.append("## Entry points")
        out.append("")
        for point in static["entry_points"][:12]:
            detail = point.get("detail") or point.get("path") or point.get("module") or ""
            out.append(f"- {point['kind']}: `{detail}`")
        out.append("")

    out.append("## Where the risk sits")
    out.append("")
    for risk in model.get("risks") or ["_Not written: the reading pass did not run._"]:
        out.append(f"- {risk}")
    out.append("")

    out.append("## What a change is most likely to break")
    out.append("")
    for item in model.get("blast_radius") or ["_Not written: the reading pass did not run._"]:
        out.append(f"- {item}")
    out.append("")

    out.append("## Tests")
    out.append("")
    out.append(f"- Command: `{test_command.get('cmd')}` ({test_command.get('confidence')} confidence, from {test_command.get('source')})")
    out.append(f"- Test files found: {len(static.get('test_map') or {})}")
    covered = sorted(
        (static.get("tests_to_code") or {}).items(), key=lambda item: -len(item[1])
    )[:8]
    for module, tests in covered:
        out.append(f"- `{module}` is covered by {len(tests)} test file(s): {', '.join(f'`{t}`' for t in tests[:3])}")
    out.append("")

    out.append("## Checks")
    out.append("")
    out.append(
        f"- Files in the tree: {files.get('total')} "
        f"({files.get('code')} code, {files.get('data')} data), "
        f"code files read by an adapter: {files.get('parsed')}"
    )
    out.append(
        "- Every code file assigned to a module: "
        + ("yes" if not validation.get("unassigned") else f"no, {len(validation['unassigned'])} left over")
    )
    out.append(
        f"- Imports: {validation.get('imports_internal')} internal resolved, "
        f"{validation.get('imports_external')} external, {validation.get('imports_stdlib')} stdlib, "
        f"{validation.get('imports_unresolved')} unresolved"
    )
    out.append(f"- Files that would not parse: {validation.get('parse_failures')}")
    analyzer = static.get("dart_analyzer") or {}
    if analyzer.get("status") == "ran":
        out.append(
            f"- Dart analyzer: {analyzer.get('diagnostics')} diagnostic(s) in "
            f"{analyzer.get('files_with_diagnostics')} file(s) "
            f"{analyzer.get('by_severity') or ''}"
        )
    elif analyzer.get("status") == "skipped":
        out.append(f"- Dart analyzer: not run, {analyzer.get('reason')}")
    if model:
        usage = model.get("usage") or {}
        out.append(
            f"- Reading pass: {model.get('provider')}:{model.get('model')}, "
            f"{usage.get('prompt_tokens')} input tokens, {usage.get('completion_tokens')} output tokens"
        )
    else:
        out.append("- Reading pass: not used")
    out.append("")

    out.append("## What this map cannot see")
    out.append("")
    unsupported = files.get("unsupported") or {}
    if unsupported:
        for language, count in unsupported.items():
            out.append(f"- {count} {language} file(s): no adapter in this build, so they are counted and not read")
    out.append(
        f"- The reading pass saw the head of {min(12, len(static.get('modules') or []))} files, "
        "not the whole tree"
    )
    out.append("- Behaviour that only shows at run time is not visible here")
    out.append("")
    return "\n".join(out)
