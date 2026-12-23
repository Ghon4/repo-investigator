"""Python: the ast module, with a regex fallback for a file that will not parse."""

from __future__ import annotations

import ast
import re

from . import ImportRef, ParsedFile, Symbol, module_name_from_path

IMPORT_RE = re.compile(r"^[ \t]*(?:from\s+([\w.]+)\s+import|import\s+([\w., ]+))", re.MULTILINE)
TEST_NAME_RE = re.compile(r"(^test_.*\.py$|.*_test\.py$)")


class PythonAdapter:
    name = "python"
    extensions = (".py", ".pyi")

    def module_name(self, path: str) -> str:
        return module_name_from_path(path)

    def is_test(self, path: str) -> bool:
        parts = path.split("/")
        name = parts[-1]
        if TEST_NAME_RE.match(name):
            return True
        return any(part in ("tests", "test") for part in parts[:-1])

    def parse(self, path: str, text: str) -> ParsedFile:
        parsed = ParsedFile(
            path=path,
            module=self.module_name(path),
            language="Python",
            ok=True,
            is_test=self.is_test(path),
            lines=text.count("\n") + 1,
        )
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            parsed.ok = False
            parsed.error = f"SyntaxError: {exc.msg} (line {exc.lineno})"
            parsed.confidence = "low"
            parsed.imports = self._regex_imports(text)
            return parsed

        module_doc = ast.get_docstring(tree)
        if module_doc:
            parsed.docstrings.append(_first_line(module_doc))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                text_doc = ast.get_docstring(node)
                if text_doc and len(parsed.docstrings) < 8:
                    parsed.docstrings.append(f"{node.name}: {_first_line(text_doc)}")
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parsed.imports.append(
                        ImportRef(raw=alias.name, module=alias.name, names=[alias.asname or alias.name], line=node.lineno)
                    )
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                raw = ("." * (node.level or 0)) + base
                parsed.imports.append(
                    ImportRef(
                        raw=raw,
                        module=base or None,
                        names=[alias.name for alias in node.names],
                        line=node.lineno,
                    )
                )
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                parsed.symbols.append(self._symbol(node, "function"))
            elif isinstance(node, ast.ClassDef):
                parsed.symbols.append(self._symbol(node, "class"))
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        parsed.symbols.append(self._symbol(child, "method", parent=node.name))
            elif isinstance(node, ast.If) and self._is_main_guard(node):
                parsed.has_main_guard = True
            elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                target = node.value.func
                called = target.id if isinstance(target, ast.Name) else getattr(target, "attr", "")
                if called in ("FastAPI", "Flask", "Application", "Quart", "Starlette"):
                    for name in node.targets:
                        if isinstance(name, ast.Name):
                            parsed.app_objects.append(f"{name.id} = {called}()")
        parsed.symbols.sort(key=lambda symbol: symbol.line)
        return parsed

    def _symbol(self, node, kind: str, parent: str | None = None) -> Symbol:
        qualname = f"{parent}.{node.name}" if parent else node.name
        decorators = []
        for decorator in node.decorator_list:
            try:
                decorators.append(ast.unparse(decorator))
            except Exception:
                decorators.append("<decorator>")
        args = len(getattr(getattr(node, "args", None), "args", []))
        return Symbol(
            kind=kind,
            name=node.name,
            qualname=qualname,
            line=node.lineno,
            end_line=getattr(node, "end_lineno", 0) or 0,
            args=args,
            decorators=decorators,
        )

    def _is_main_guard(self, node: ast.If) -> bool:
        test = node.test
        return (
            isinstance(test, ast.Compare)
            and isinstance(test.left, ast.Name)
            and test.left.id == "__name__"
            and len(test.comparators) == 1
            and isinstance(test.comparators[0], ast.Constant)
            and test.comparators[0].value == "__main__"
        )

    def _regex_imports(self, text: str) -> list[ImportRef]:
        found: list[ImportRef] = []
        for match in IMPORT_RE.finditer(text):
            raw = match.group(1) or match.group(2) or ""
            for piece in raw.split(","):
                name = piece.strip().split(" as ")[0].strip()
                if name:
                    found.append(ImportRef(raw=name, module=name, line=text[: match.start()].count("\n") + 1))
        return found


def _first_line(text: str) -> str:
    for line in text.strip().splitlines():
        line = line.strip()
        if line:
            return line[:200]
    return ""
