from pathlib import Path

from repo_investigator.candidates import Candidate
from repo_investigator.reproducer import (
    Run,
    analyze_script,
    expected_language,
    guard_script,
    judge,
    place_script,
)

GOOD = """import 'package:thing/thing.dart';
void main() {
  print('MARKER_SEEN');
}
"""


def candidate(**overrides) -> Candidate:
    base = dict(
        id="c-1", source="issue", title="t", summary="s", where=["lib/a.dart"],
        symbols=[], correct="c", proof="p", failing_test="f", est_lines=3, est_files=1,
        behaviour="module-visible",
    )
    base.update(overrides)
    return Candidate(**base)


def test_the_language_comes_from_the_files_not_the_model():
    assert expected_language(candidate(where=["lib/a.dart"])) == "dart"
    assert expected_language(candidate(where=["src/a.py"])) == "python"


def test_a_clean_script_passes_the_guard():
    assert guard_script(GOOD, "dart", "MARKER_SEEN") == []


def test_the_guard_catches_network_writes_and_a_missing_marker():
    problems = guard_script(
        "import 'package:thing/thing.dart';\nvoid main() { HttpClient.getUrl(Uri.parse('http://x')); }\n",
        "dart", "MARKER_SEEN",
    )
    assert any("never prints its marker" in problem for problem in problems)
    assert any("network" in problem for problem in problems)


def test_a_long_script_is_refused():
    problems = guard_script("import 'package:x/x.dart';\n" + "// pad\n" * 250 + "print('MARKER_SEEN');",
                            "dart", "MARKER_SEEN")
    assert any("line cap" in problem for problem in problems)


def test_the_marker_decides_not_the_exit_code():
    pinned = Run(ok=True, exit_code=0, seconds=0.4, stdout="MARKER_SEEN")
    comparison = Run(ok=True, exit_code=0, seconds=0.3, stdout="")
    verdict, reason = judge(pinned, comparison, "MARKER_SEEN", "fix:abc123")
    assert verdict == "proven"
    assert "tells broken from fixed" in reason


def test_a_script_that_never_sees_the_defect_proves_nothing():
    pinned = Run(ok=True, exit_code=0, seconds=0.2, stdout="all good")
    verdict, reason = judge(pinned, None, "MARKER_SEEN", "")
    assert verdict == "not_proven"
    assert "without printing" in reason


def test_a_defect_already_fixed_in_the_release_is_dropped():
    pinned = Run(ok=False, exit_code=1, seconds=0.4, stdout="MARKER_SEEN")
    comparison = Run(ok=True, exit_code=0, seconds=0.3, stdout="")
    verdict, reason = judge(pinned, comparison, "MARKER_SEEN", "v1.2.0")
    assert verdict == "already_fixed"


def test_a_named_comparison_commit_proves_the_script_tells_broken_from_fixed():
    pinned = Run(ok=False, exit_code=1, seconds=0.4, stdout="MARKER_SEEN")
    comparison = Run(ok=True, exit_code=0, seconds=0.3, stdout="")
    verdict, reason = judge(pinned, comparison, "MARKER_SEEN", "94bd0c4e8948", explicit=True)
    assert verdict == "proven"
    assert "tells broken from fixed" in reason


def test_a_named_comparison_that_never_ran_proves_nothing():
    pinned = Run(ok=False, exit_code=255, seconds=0.2, stdout="MARKER_SEEN")
    verdict, reason = judge(pinned, None, "MARKER_SEEN", "94bd0c4e8948", explicit=True)
    assert verdict == "not_proven"
    assert "never ran" in reason


def test_a_defect_still_present_upstream_is_kept():
    pinned = Run(ok=False, exit_code=1, seconds=0.4, stdout="MARKER_SEEN")
    comparison = Run(ok=False, exit_code=1, seconds=0.3, stdout="MARKER_SEEN")
    verdict, _reason = judge(pinned, comparison, "MARKER_SEEN", "v1.2.0")
    assert verdict == "proven"


def test_an_unrun_script_says_why():
    pinned = Run(ok=False, exit_code=None, seconds=0.0, skipped_reason="only in the CI container")
    verdict, reason = judge(pinned, None, "MARKER_SEEN", "")
    assert verdict == "not_run"
    assert "CI" in reason


def test_the_script_is_placed_where_the_package_resolves(tmp_path: Path):
    target, command = place_script(tmp_path, GOOD, "dart", "repro_x")
    assert target == tmp_path / "tool" / "repro_x.dart"
    assert command == ["dart", "run", "tool/repro_x.dart"]
    assert target.read_text() == GOOD
    py_target, py_command = place_script(tmp_path, "import os\nprint(1)\n", "python", "repro_y")
    assert py_target.name == "repro_y.py"
    assert py_command == ["python", "repro_y.py"]


def test_a_python_script_that_will_not_compile_is_caught(tmp_path: Path):
    target = tmp_path / "broken.py"
    target.write_text("def broken(:\n", encoding="utf-8")
    result = analyze_script(tmp_path, target, "python")
    assert result.ok is False
