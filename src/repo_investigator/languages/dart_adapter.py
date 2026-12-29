"""Dart: imports, parts and declarations, read from the source.

The analyzer's JSON output is used to check that a file resolves (see
`analyzer_report`); the symbol index comes from the source itself, so mapping
never needs a `pub get` or a build.
"""

from __future__ import annotations

import json
import posixpath
import re
import shutil
import subprocess
from pathlib import Path

from . import ImportRef, ParsedFile, Symbol

URI_RE = re.compile(r"""^\s*(?:import|export|part)\s+['"]([^'"]+)['"]""", re.MULTILINE)
CLASS_RE = re.compile(
    r"^\s*(?:abstract\s+|base\s+|final\s+|sealed\s+|interface\s+|augment\s+)*"
    r"(class|mixin|enum|extension)\s+(\w+)"
)
TYPEDEF_RE = re.compile(r"^\s*typedef\s+(\w+)")
FUNCTION_RE = re.compile(
    r"^(\s*)(?:@\w+\s+)?(?:static\s+)?(?:external\s+)?(?:Future<[^>]*>|Stream<[^>]*>|void|int|String|bool|double|num|dynamic|var|"
    r"[A-Z]\w*(?:<[^>]*>)?)\s+(\w+)\s*\("
)
TEST_NAME_RE = re.compile(r"_test\.dart$")
DOC_LINE_RE = re.compile(r"^\s*///\s?(.*)$")
DOC_BLOCK_RE = re.compile(r"^\s*/\*\*(.*?)\*/\s*$")
MAX_DOCSTRINGS = 8


class DartAdapter:
    name = "dart"
    extensions = (".dart",)

    def module_name(self, path: str) -> str:
        return dart_module(path)

    def is_test(self, path: str) -> bool:
        parts = path.split("/")
        return TEST_NAME_RE.search(parts[-1]) is not None or "test" in parts[:-1]

    def parse(self, path: str, text: str) -> ParsedFile:
        parsed = ParsedFile(
            path=path,
            module=self.module_name(path),
            language="Dart",
            ok=True,
            is_test=self.is_test(path),
            lines=text.count("\n") + 1,
        )
        for match in URI_RE.finditer(text):
            uri = match.group(1)
            parsed.imports.append(self._import_ref(uri, path, text[: match.start()].count("\n") + 1))
        parsed.symbols = self._symbols(text)
        parsed.docstrings = self._docstrings(text, parsed.module)
        return parsed

    def _docstrings(self, text: str, module: str) -> list[str]:
        """What a file promises, from its `///` and `/** */` comments.

        A doc comment belongs to the declaration under it, so the promise is
        recorded with that name; one at the top of the file belongs to the
        library. Only the first sentence of each is kept.
        """
        found: list[str] = []
        pending: list[str] = []
        in_block = False
        declared = False
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if in_block:
                head, marker, _ = line.partition("*/")
                pending.append(" ".join(head.lstrip("*").split()))
                if marker:
                    in_block = False
                continue
            if line.startswith("/**"):
                rest = line[3:]
                head, marker, _ = rest.partition("*/")
                pending.append(" ".join(head.lstrip("*").split()))
                in_block = not marker
                continue
            doc = DOC_LINE_RE.match(raw_line)
            if doc:
                pending.append(doc.group(1).strip())
                continue
            if not pending:
                continue
            if not line or line.startswith(("@", "//", "/*", "*")):
                continue
            name = _declared_name(line)
            if name is None and line.startswith("library") and not declared:
                name = module
            if name:
                declared = True
                sentence = _first_sentence(" ".join(part for part in pending if part))
                if sentence and len(found) < MAX_DOCSTRINGS:
                    found.append(f"{name}: {sentence}")
            pending = []
        if pending and len(found) < MAX_DOCSTRINGS:
            sentence = _first_sentence(" ".join(part for part in pending if part))
            if sentence:
                found.append(f"{module}: {sentence}")
        return found

    def _import_ref(self, uri: str, path: str, line: int) -> ImportRef:
        if uri.startswith("dart:"):
            return ImportRef(raw=uri, module=uri.split(":", 1)[1], kind="stdlib", line=line)
        if uri.startswith("package:"):
            body = uri[len("package:"):]
            package, _, rest = body.partition("/")
            target = rest if rest else body
            if target.startswith("lib/"):
                target = target[len("lib/"):]
            return ImportRef(
                raw=uri,
                module=dart_module(target),
                kind="package",
                names=[package],
                line=line,
            )
        if uri.startswith("http://") or uri.startswith("https://"):
            return ImportRef(raw=uri, module=None, kind="external", line=line)
        target = posixpath.normpath(posixpath.join(posixpath.dirname(path), uri))
        return ImportRef(raw=uri, module=dart_module(target), kind="internal", line=line)

    def _symbols(self, text: str) -> list[Symbol]:
        symbols: list[Symbol] = []
        depth = 0
        class_name: str | None = None
        class_depth = 0
        for number, raw_line in enumerate(text.splitlines(), start=1):
            line = _strip_comment(raw_line)
            declaration = CLASS_RE.match(line)
            if declaration:
                kind, name = declaration.group(1), declaration.group(2)
                symbols.append(
                    Symbol(
                        kind={"class": "class", "mixin": "mixin", "enum": "enum", "extension": "extension"}[kind],
                        name=name,
                        qualname=name,
                        line=number,
                    )
                )
                if kind == "class" and class_name is None:
                    class_name = name
                    class_depth = depth + 1
            else:
                typedef = TYPEDEF_RE.match(line)
                if typedef:
                    symbols.append(
                        Symbol(kind="typedef", name=typedef.group(1), qualname=typedef.group(1), line=number)
                    )
                else:
                    function = FUNCTION_RE.match(line)
                    if function:
                        indent, name = len(function.group(1)), function.group(2)
                        if class_name and depth >= class_depth and indent > 0:
                            symbols.append(
                                Symbol(
                                    kind="method",
                                    name=name,
                                    qualname=f"{class_name}.{name}",
                                    line=number,
                                )
                            )
                        elif indent == 0:
                            symbols.append(
                                Symbol(kind="function", name=name, qualname=name, line=number)
                            )
            depth += line.count("{") - line.count("}")
            if class_name and depth < class_depth:
                class_name = None
        return symbols


KEYWORDS = {"const", "final", "var", "new", "return", "await", "if", "for", "while",
            "switch", "case", "else", "try", "catch", "throw", "yield", "super", "this"}


def _declared_name(line: str) -> str | None:
    """The name a doc comment is attached to, if this line declares one."""
    declaration = CLASS_RE.match(line)
    if declaration and declaration.group(2) not in KEYWORDS:
        return declaration.group(2)
    typedef = TYPEDEF_RE.match(line)
    if typedef and typedef.group(1) not in KEYWORDS:
        return typedef.group(1)
    function = FUNCTION_RE.match(line)
    if function and function.group(2) not in KEYWORDS and line.rstrip().endswith(("{", "=>", ";", "=> {")):
        return function.group(2)
    return None


def _first_sentence(text: str) -> str:
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return ""
    for index, character in enumerate(cleaned):
        if character == "." and (index + 1 == len(cleaned) or cleaned[index + 1] == " "):
            return cleaned[: index + 1]
    return cleaned[:240]


def dart_module(path: str) -> str:
    """A Dart file to a module name. `lib/` is the package root and is dropped;
    `src/` is part of the name, unlike a Python src layout."""
    parts = [part for part in path.replace("\\", "/").split("/") if part and part != "."]
    if parts and parts[0] == "lib":
        parts = parts[1:]
    if not parts:
        return "<root>"
    last = parts[-1]
    stem = last[: -len(".dart")] if last.endswith(".dart") else last
    return ".".join([*parts[:-1], stem])


def _strip_comment(line: str) -> str:
    index = line.find("//")
    return line[:index] if index >= 0 else line


def analyzer_report(root: Path, timeout: int = 180) -> dict:
    """Run `dart analyze --format json` when the SDK is on PATH.

    Mapping never needs this; it is here so a map can say whether the analyzer
    agrees that the files resolve.
    """
    dart = shutil.which("dart")
    if dart is None:
        return {"status": "skipped", "reason": "no dart on PATH"}
    try:
        result = subprocess.run(
            [dart, "analyze", "--format", "json", "."],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"status": "timeout"}
    payload = _first_json(result.stdout)
    if payload is None:
        return {"status": "unparsed", "stderr": (result.stderr or "")[:300]}
    diagnostics = payload.get("diagnostics") or []
    by_severity: dict[str, int] = {}
    files: dict[str, int] = {}
    for item in diagnostics:
        severity = item.get("severity", "UNKNOWN")
        by_severity[severity] = by_severity.get(severity, 0) + 1
        path = (item.get("location") or {}).get("file", "")
        files[path] = files.get(path, 0) + 1
    return {
        "status": "ran",
        "diagnostics": len(diagnostics),
        "by_severity": by_severity,
        "files_with_diagnostics": len(files),
    }


def _first_json(text: str) -> dict | None:
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return None
