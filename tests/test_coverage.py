from pathlib import Path

from repo_investigator import coverage
from repo_investigator.errors import InvestigatorError


class FakeClient:
    def __init__(self, files: dict[str, str]):
        self.files = files
        self.asked: list[str] = []

    def get(self, path, params=None):
        import base64

        self.asked.append(path)
        text = self.files.get(path)
        if text is None:
            raise InvestigatorError("not found")
        return {"content": base64.b64encode(text.encode()).decode()}


def _repo(tmp_path: Path, text: str) -> Path:
    root = tmp_path / "repo"
    workflows = root / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(text, encoding="utf-8")
    return root


def test_a_minimum_written_in_the_workflow_is_read(tmp_path: Path):
    root = _repo(tmp_path, "jobs:\n  t:\n    steps:\n      - run: very_good test --coverage --min-coverage 100 --report-on lib\n")
    gate = coverage.find_gate(root)
    assert gate["minimum"] == 100
    assert gate["report_on"] == "lib"
    assert gate["source"] == ".github/workflows/ci.yml"


def test_a_minimum_kept_in_a_called_workflow_is_fetched(tmp_path: Path):
    root = _repo(
        tmp_path,
        "jobs:\n  b:\n    uses: VeryGoodOpenSource/very_good_workflows/.github/workflows/flutter_package.yml@v2\n",
    )
    client = FakeClient(
        {
            "/repos/VeryGoodOpenSource/very_good_workflows/contents/.github/workflows/flutter_package.yml": (
                "on:\n  workflow_call:\n    inputs:\n      min_coverage:\n        required: false\n"
                "        type: number\n        default: 100\n      report_on:\n        required: false\n"
                "        type: string\n        default: \"lib\"\n"
            )
        }
    )
    gate = coverage.find_gate(root, client, "VeryGoodOpenSource", "very_good_cli")
    assert gate["minimum"] == 100
    assert gate["report_on"] == "lib"
    assert gate["source"].endswith("flutter_package.yml@v2")
    assert client.asked


def test_a_repository_with_no_minimum_has_no_gate(tmp_path: Path):
    root = _repo(tmp_path, "jobs:\n  t:\n    steps:\n      - run: dart test\n")
    assert coverage.find_gate(root)["minimum"] is None


def test_line_coverage_is_read_from_lcov_and_can_be_limited_to_one_directory():
    text = (
        "SF:lib/a.dart\nLF:10\nLH:9\nend_of_record\n"
        "SF:test/a_test.dart\nLF:20\nLH:20\nend_of_record\n"
    )
    everything = coverage.lcov_percent(text)
    assert everything["percent"] == 96.67
    assert everything["lines_found"] == 30
    lib_only = coverage.lcov_percent(text, "lib")
    assert lib_only["percent"] == 90.0
    assert lib_only["files"] == 1


def test_a_run_without_execution_does_not_measure(tmp_path: Path):
    result = coverage.measure(tmp_path, "dart test", {"minimum": 100}, execute=False)
    assert result["status"] == "not_run"
    assert result["minimum"] == 100
