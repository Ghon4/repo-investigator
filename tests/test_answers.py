import json
from pathlib import Path

from repo_investigator.answers import find_previous_run, recorded_answers
from repo_investigator.budget import Budget
from repo_investigator.model.base import AnswerCache, Message, Model, Reply, Usage, request_hash
from repo_investigator.runlog import Run


class CountingProvider:
    name = "counting"
    provider_label = "counting:model"
    model = "model"

    def __init__(self, text: str = '{"ok": true}'):
        self.text = text
        self.calls = 0

    def complete(self, messages, *, temperature, json_mode):
        self.calls += 1
        return Reply(text=self.text, provider=self.name, model=self.model,
                     usage=Usage(prompt_tokens=11, completion_tokens=2))


def _finished_run(root: Path, repo: str, sha: str, digest: str, text: str) -> Run:
    run = Run.create(root, repo)
    run.meta["pinned_sha"] = sha
    run.mark_stage("s0", "done")
    run.write_json("stages/s1/model.json", {"purpose": "x"})
    run.mark_stage("s1", "done")
    run.record_model_call(
        {
            "seq": 1, "stage": "s1", "source": "live", "ok": True, "request_hash": digest,
            "response_text": text, "provider": "counting", "model": "model",
            "usage": {"prompt_tokens": 11, "completion_tokens": 2},
        }
    )
    run.save()
    return run


def test_a_finished_run_for_the_same_commit_is_found(tmp_path: Path):
    digest = request_hash("s1", [Message("user", "hi")], True, 0.0)
    first = _finished_run(tmp_path, "Ghon4/x", "a" * 40, digest, "hello")
    found = find_previous_run(tmp_path, "Ghon4/x", "a" * 40)
    assert found is not None and found.id == first.id
    assert find_previous_run(tmp_path, "Ghon4/x", "b" * 40) is None
    assert find_previous_run(tmp_path, "Ghon4/other", "a" * 40) is None


def test_a_run_that_stopped_before_the_model_is_not_reused(tmp_path: Path):
    run = Run.create(tmp_path, "Ghon4/x")
    run.meta["pinned_sha"] = "a" * 40
    run.mark_stage("s0", "done")
    run.mark_stage("s1", "stopped", reason="no model")
    run.save()
    assert find_previous_run(tmp_path, "Ghon4/x", "a" * 40) is None


def test_the_cache_answers_without_calling_a_provider():
    digest = request_hash("s1", [Message("user", "hi")], True, 0.0)
    provider = CountingProvider()
    entries = [{"ok": True, "request_hash": digest, "response_text": "recorded text",
                "provider": "gemini", "model": "m", "usage": {"prompt_tokens": 9, "completion_tokens": 1}}]
    log = []
    model = Model([provider], sink=log.append, budget=Budget(), cache=AnswerCache(entries))
    reply = model.complete("s1", [Message("user", "hi")], json_mode=True)
    assert reply.text == "recorded text"
    assert provider.calls == 0
    assert log[0]["source"] == "recorded"


def test_the_cache_misses_and_the_call_goes_live():
    provider = CountingProvider()
    model = Model([provider], sink=lambda entry: None, budget=Budget(), cache=AnswerCache([]))
    reply = model.complete("s1", [Message("user", "different")], json_mode=True)
    assert reply.text == '{"ok": true}'
    assert provider.calls == 1


def test_recorded_answers_skip_failed_calls(tmp_path: Path):
    run = Run.create(tmp_path, "Ghon4/x")
    run.record_model_call({"seq": 1, "ok": False, "request_hash": "x"})
    run.record_model_call({"seq": 2, "ok": True, "request_hash": "y"})
    assert [call["seq"] for call in recorded_answers(run)] == [2]
