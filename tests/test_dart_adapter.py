from repo_investigator.languages.dart_adapter import DartAdapter

SOURCE = """import 'dart:async';
import 'package:arabic_guard/arabic_guard.dart';
import 'package:flutter/widgets.dart';
import '../src/util.dart';

class Guard {
  void check() {}
  String label() => 'guard';
}

enum Mode { strict, loose }

mixin Tracing {}

String guard(String value) => value;
"""


def test_module_names_follow_the_package_layout():
    adapter = DartAdapter()
    assert adapter.module_name("lib/arabic_guard.dart") == "arabic_guard"
    assert adapter.module_name("lib/src/fold.dart") == "src.fold"
    assert adapter.module_name("test/guard_test.dart") == "test.guard_test"


def test_test_files_are_recognised():
    adapter = DartAdapter()
    assert adapter.is_test("test/guard_test.dart") is True
    assert adapter.is_test("test/fixtures/sample.dart") is True
    assert adapter.is_test("lib/src/fold.dart") is False


def test_imports_are_classified():
    parsed = DartAdapter().parse("lib/src/guard.dart", SOURCE)
    kinds = {ref.raw: ref.kind for ref in parsed.imports}
    assert kinds["dart:async"] == "stdlib"
    assert kinds["package:arabic_guard/arabic_guard.dart"] == "package"
    assert kinds["package:flutter/widgets.dart"] == "package"
    assert kinds["../src/util.dart"] == "internal"
    relative = next(ref for ref in parsed.imports if ref.kind == "internal")
    assert relative.module == "src.util"


def test_a_relative_import_resolves_against_the_file():
    parsed = DartAdapter().parse("lib/src/deep/thing.dart", "import '../../top.dart';\n")
    assert parsed.imports[0].module == "top"


def test_symbols_carry_lines_and_owners():
    parsed = DartAdapter().parse("lib/src/guard.dart", SOURCE)
    names = {symbol.qualname: symbol for symbol in parsed.symbols}
    assert names["Guard"].kind == "class"
    assert names["Guard.check"].kind == "method"
    assert names["Guard.label"].line == 8
    assert names["Mode"].kind == "enum"
    assert names["Tracing"].kind == "mixin"
    assert names["guard"].kind == "function"


def test_a_doc_comment_is_recorded_with_the_declaration_it_describes():
    from repo_investigator.languages.dart_adapter import DartAdapter

    text = (
        "/// The ledger keeps one row per value day.\n"
        "/// It never rewrites an earlier row.\n"
        "class Ledger {\n"
        "  /// Adds a row and returns its index.\n"
        "  int add(String row) => 0;\n"
        "}\n"
    )
    parsed = DartAdapter().parse("lib/ledger.dart", text)
    assert parsed.docstrings == [
        "Ledger: The ledger keeps one row per value day.",
        "add: Adds a row and returns its index.",
    ]


def test_a_plain_comment_is_not_a_promise():
    from repo_investigator.languages.dart_adapter import DartAdapter

    text = "// just a note\nclass Ledger {}\n"
    assert DartAdapter().parse("lib/ledger.dart", text).docstrings == []


def test_a_doc_comment_at_the_top_of_a_file_belongs_to_the_library():
    from repo_investigator.languages.dart_adapter import DartAdapter

    text = "/// The public entry points of the package.\nlibrary;\n"
    parsed = DartAdapter().parse("lib/very_good_cli.dart", text)
    assert parsed.docstrings == ["very_good_cli: The public entry points of the package."]


def test_a_block_doc_comment_is_read_too():
    from repo_investigator.languages.dart_adapter import DartAdapter

    text = "/**\n * Counts the rows a run wrote.\n */\nint countRows() => 0;\n"
    assert DartAdapter().parse("lib/count.dart", text).docstrings == [
        "countRows: Counts the rows a run wrote."
    ]


def test_the_number_of_promises_per_file_is_capped():
    from repo_investigator.languages.dart_adapter import DartAdapter

    text = "".join(f"/// Promise {index}.\nint f{index}() => 0;\n" for index in range(12))
    assert len(DartAdapter().parse("lib/many.dart", text).docstrings) == 8
