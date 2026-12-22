from repo_investigator.languages import adapter_for
from repo_investigator.languages.python_adapter import PythonAdapter


def test_module_names_follow_the_src_layout():
    adapter = PythonAdapter()
    assert adapter.module_name("src/pkg/core.py") == "pkg.core"
    assert adapter.module_name("src/pkg/__init__.py") == "pkg"
    assert adapter.module_name("setup.py") == "setup"


def test_reads_imports_symbols_and_the_main_guard():
    source = (
        "import json\nfrom .util import double\n\n"
        "class Answer:\n    def value(self):\n        return 1\n\n"
        "def main():\n    return 0\n\n"
        "if __name__ == '__main__':\n    main()\n"
    )
    parsed = PythonAdapter().parse("src/pkg/core.py", source)
    assert parsed.ok
    raw = [ref.raw for ref in parsed.imports]
    assert "json" in raw and ".util" in raw
    qualnames = [symbol.qualname for symbol in parsed.symbols]
    assert "Answer" in qualnames and "Answer.value" in qualnames and "main" in qualnames
    assert parsed.has_main_guard is True


def test_finds_application_objects():
    parsed = PythonAdapter().parse("app.py", "from fastapi import FastAPI\napp = FastAPI()\n")
    assert parsed.app_objects == ["app = FastAPI()"]


def test_a_file_that_will_not_parse_falls_back_to_regex():
    parsed = PythonAdapter().parse("src/pkg/broken.py", "import json\nfrom os import path\ndef broken(:\n")
    assert parsed.ok is False
    assert parsed.confidence == "low"
    assert {ref.raw for ref in parsed.imports} == {"json", "os"}


def test_test_files_are_recognised():
    adapter = PythonAdapter()
    assert adapter.is_test("tests/test_core.py") is True
    assert adapter.is_test("src/pkg/core.py") is False


def test_a_language_without_an_adapter_is_assigned_but_not_claimed():
    adapter = adapter_for("cmd/server/main.go")
    parsed = adapter.parse("cmd/server/main.go", "package main\n")
    assert parsed.confidence == "none"
    assert parsed.module == "cmd.server.main"
