from pathlib import Path

import pytest

from repo_investigator import publisher
from repo_investigator.errors import InvestigatorError, StopRun
from repo_investigator.publisher import PublishRefused
from repo_investigator.runlog import Run
from repo_investigator.stages import Context
from repo_investigator.stages import s7_package


class FakeClient:
    def __init__(self, *, permission="write", can_open=True, workflows=None, duplicates=None, runs=None):
        self.token = "t"
        self.permission = permission
        self.can_open = can_open
        self.workflows = workflows if workflows is not None else []
        self.duplicates = duplicates or []
        self.runs = runs or []
        self.posts = []
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        if path.endswith("/actions/permissions/workflow"):
            return {"default_workflow_permissions": self.permission,
                    "can_approve_pull_request_reviews": self.can_open}
        if path.endswith("/contents/.github/workflows"):
            return [{"path": p} for p in self.workflows]
        if "/contents/" in path:
            import base64
            return {"content": base64.b64encode(b"on:\n  workflow_dispatch:\n").decode()}
        if path == "/search/issues":
            return {"items": self.duplicates}
        if path.endswith("/actions/runs"):
            return {"workflow_runs": self.runs}
        return {}

    def post(self, path, payload=None):
        self.posts.append((path, payload))
        if path.endswith("/pulls"):
            return {"number": 7, "html_url": "https://github.com/Ghon4/mal-ledger/pull/7"}
        return {}


def test_a_repository_that_is_not_his_is_refused():
    with pytest.raises(PublishRefused) as caught:
        publisher.ensure_own_repo("someoneelse")
    assert "keeps the patch" in str(caught.value)
    publisher.ensure_own_repo("Ghon4")


def test_a_repository_that_forbids_workflow_pull_requests_stops_the_run():
    with pytest.raises(PublishRefused) as caught:
        publisher.require_pull_request_permission(FakeClient(can_open=False), "Ghon4", "mal-ledger")
    assert "open pull requests" in str(caught.value)
    assert "his to change" in str(caught.value)


def test_a_read_only_default_is_not_a_refusal_on_its_own():
    settings = publisher.require_pull_request_permission(
        FakeClient(permission="read", can_open=True), "Ghon4", "mal-ledger"
    )
    assert settings["default"] == "read"
    assert settings["can_open_pull_requests"] is True


def test_a_settings_endpoint_a_workflow_token_cannot_read_is_not_a_refusal():
    class Forbidden(FakeClient):
        def get(self, path, params=None):
            if path.endswith("/actions/permissions/workflow"):
                raise InvestigatorError("HTTP 403 on /repos/Ghon4/mal-ledger/actions/permissions/workflow")
            return super().get(path, params)

    settings = publisher.require_pull_request_permission(Forbidden(), "Ghon4", "mal-ledger")
    assert settings["can_open_pull_requests"] is None
    assert settings["readable"] is False
    assert "403" in settings["reason"]


def test_a_refused_pull_request_says_so_instead_of_raising_raw():
    class NoPullRequest(FakeClient):
        def post(self, path, payload=None):
            raise InvestigatorError("HTTP 403 on /repos/Ghon4/mal-ledger/pulls")

    with pytest.raises(PublishRefused) as caught:
        publisher.open_pull_request(
            NoPullRequest(), "Ghon4", "mal-ledger", head="b", base="main", title="t", body="b"
        )
    assert "refused the pull request" in str(caught.value)


def test_only_workflows_that_can_be_started_by_hand_are_offered():
    client = FakeClient(workflows=[".github/workflows/tests.yml"])
    assert publisher.dispatchable_workflows(client, "Ghon4", "mal-ledger") == [
        {"path": ".github/workflows/tests.yml", "name": "tests"}
    ]


def test_the_duplicate_search_asks_about_open_and_closed_work():
    client = FakeClient(duplicates=[{"number": 4, "title": "same fix", "state": "closed"}])
    found = publisher.duplicate_search(client, "Ghon4", "mal-ledger", ["day 6 interest", "runner.dart"])
    assert found["status"] == "checked"
    assert found["matches"][0]["number"] == 4
    assert client.calls[-1][1]["state"] == "all"


def test_the_body_says_when_no_separate_check_ran():
    from repo_investigator import packager

    lines = packager._check_lines({"ran": False})
    assert "no separate check ran" in lines[0]
    assert "the evidence" in lines[0]


def test_the_body_links_the_dispatched_run():
    from repo_investigator import packager

    lines = packager._check_lines({"ran": True, "url": "https://example.test/run/1", "conclusion": "success"})
    assert "https://example.test/run/1" in lines[0]
    assert "success" in lines[0]


def _finished_run(tmp_path: Path) -> Run:
    from test_package import _finished_run as build

    return build(tmp_path)


def _candidate() -> dict:
    from test_package import _candidate as build

    return build()


def test_publishing_stops_with_a_sentence_when_the_repo_forbids_it(tmp_path: Path):
    run = _finished_run(tmp_path)
    client = FakeClient(can_open=False)
    ctx = Context(run=run, repo="Ghon4/mal-ledger", owner="Ghon4", name="mal-ledger",
                  model=None, options={"candidate": _candidate(), "publish": True, "client": client})
    with pytest.raises(StopRun) as caught:
        s7_package.run(ctx)
    assert "his to change" in str(caught.value)
    assert client.posts == []


def test_the_tool_never_dispatches_its_own_workflow():
    client = FakeClient(workflows=[".github/workflows/investigate.yml", ".github/workflows/tests.yml"])
    found = publisher.dispatchable_workflows(client, "Ghon4", "mal-ledger")
    assert [item["name"] for item in found] == ["tests"]


def test_a_fix_already_on_main_is_not_opened_again():
    class MainClient(FakeClient):
        def __init__(self, text):
            super().__init__()
            self.text = text

        def get(self, path, params=None):
            if "/contents/" in path:
                import base64
                return {"content": base64.b64encode(self.text.encode()).decode()}
            return super().get(path, params)

    patch = "--- a/lib/x.dart\n+++ b/lib/x.dart\n@@ -1 +1 @@\n-old\n+new line\n"
    assert publisher.already_on_main(MainClient("new line\n"), "Ghon4", "mal-ledger", patch)["status"] == "present"
    assert publisher.already_on_main(MainClient("old\n"), "Ghon4", "mal-ledger", patch)["status"] == "absent"


def test_a_comment_that_was_reworded_does_not_hide_a_landed_fix():
    class MainClient(FakeClient):
        def __init__(self, text):
            super().__init__()
            self.text = text

        def get(self, path, params=None):
            if "/contents/" in path:
                import base64
                return {"content": base64.b64encode(self.text.encode()).decode()}
            return super().get(path, params)

    patch = (
        "--- a/lib/x.dart\n+++ b/lib/x.dart\n@@ -1,2 +1,3 @@\n"
        "+  // a different comment now\n"
        "-  old();\n+  newLine();\n"
    )
    result = publisher.already_on_main(MainClient("  newLine();\n"), "Ghon4", "mal-ledger", patch)
    assert result["status"] == "present"


def test_the_command_line_gives_the_publish_step_a_client(tmp_path, monkeypatch):
    from repo_investigator import cli

    seen = {}

    def fake_investigate(args):
        seen["args"] = args
        return 0

    monkeypatch.setattr(cli, "_investigate", fake_investigate)
    cli.main(["run", "Ghon4/mal-ledger", "--publish", "--intake-only"])
    assert seen["args"].publish is True
