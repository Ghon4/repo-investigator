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
