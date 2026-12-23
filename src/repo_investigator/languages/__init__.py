"""The language interface the static pass sits behind.

One adapter ships today: Python. The interface exists so the Dart adapter the
allowlist needs can be added without touching the mapper.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Protocol


@dataclass
class ImportRef:
    raw: str
    module: str | None = None
    kind: str = "unknown"  # internal | stdlib | external | unresolved
    names: list[str] = field(default_factory=list)
    line: int = 0


@dataclass
class Symbol:
    kind: str  # class | function | method
    name: str
    qualname: str
    line: int
    end_line: int = 0
    args: int = 0
    decorators: list[str] = field(default_factory=list)


@dataclass
class ParsedFile:
    path: str
    module: str
    language: str
    ok: bool
    error: str | None = None
    imports: list[ImportRef] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)
    is_test: bool = False
    has_main_guard: bool = False
    app_objects: list[str] = field(default_factory=list)
    docstrings: list[str] = field(default_factory=list)
    lines: int = 0
    confidence: str = "high"

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "module": self.module,
            "language": self.language,
            "ok": self.ok,
            "error": self.error,
            "imports": [
                {"raw": i.raw, "module": i.module, "kind": i.kind, "names": i.names, "line": i.line}
                for i in self.imports
            ],
            "symbols": [
                {
                    "kind": s.kind, "name": s.name, "qualname": s.qualname, "line": s.line,
                    "end_line": s.end_line, "args": s.args, "decorators": s.decorators,
                }
                for s in self.symbols
            ],
            "is_test": self.is_test,
            "has_main_guard": self.has_main_guard,
            "app_objects": self.app_objects,
            "docstrings": self.docstrings,
            "lines": self.lines,
            "confidence": self.confidence,
        }


class LanguageAdapter(Protocol):
    name: str
    extensions: tuple[str, ...]

    def module_name(self, path: str) -> str: ...

    def is_test(self, path: str) -> bool: ...

    def parse(self, path: str, text: str) -> ParsedFile: ...


class UnsupportedLanguage:
    """Assigns files to modules and says plainly that it cannot read them."""

    name = "unsupported"
    extensions: tuple[str, ...] = ()

    def __init__(self, language: str) -> None:
        self.language = language

    def module_name(self, path: str) -> str:
        return module_name_from_path(path)

    def is_test(self, path: str) -> bool:
        return False

    def parse(self, path: str, text: str) -> ParsedFile:
        return ParsedFile(
            path=path,
            module=self.module_name(path),
            language=self.language,
            ok=False,
            error=f"no {self.language} parser in this build",
            lines=text.count("\n") + 1,
            confidence="none",
        )


def module_name_from_path(path: str) -> str:
    parts = list(PurePosixPath(path).parts)
    if parts and parts[0] in ("src", "lib"):
        parts = parts[1:]
    if not parts:
        return "<root>"
    stem = parts[-1]
    if "." in stem:
        stem = stem.rsplit(".", 1)[0]
    body = parts[:-1] + ([] if stem in ("__init__", "index", "mod") else [stem])
    if not body:
        return "<root>"
    return ".".join(body)


_ADAPTERS: list[LanguageAdapter] = []
_LANGUAGES_BY_SUFFIX: dict[str, str] = {}


def register(adapter: LanguageAdapter, language: str) -> None:
    _ADAPTERS.append(adapter)
    for suffix in adapter.extensions:
        _LANGUAGES_BY_SUFFIX[suffix] = language


def adapter_for(path: str, language: str | None = None) -> LanguageAdapter:
    suffix = PurePosixPath(path).suffix.lower()
    for adapter in _ADAPTERS:
        if suffix in adapter.extensions:
            return adapter
    return UnsupportedLanguage(language or suffix.lstrip(".") or "unknown")


def _bootstrap() -> None:
    if _ADAPTERS:
        return
    from .dart_adapter import DartAdapter
    from .python_adapter import PythonAdapter

    register(PythonAdapter(), "Python")
    register(DartAdapter(), "Dart")


_bootstrap()
