import json

import pytest

from repo_investigator.budget import Budget
from repo_investigator.errors import ModelError, QuotaError, ReplayDiverged
from repo_investigator.model.base import Message, Model, Reply, ReplayLog, Usage, request_hash


class FakeProvider:
    name = "fake"
    provider_label = "fake:model"

    def __init__(self, text: str, tokens: int = 10, error: Exception | None = None):
        self.text = text
        self.tokens = tokens
        self.error = error
        self.model = "model"
        self.calls = 0

    def complete(self, messages, *, temperature, json_mode):
        self.calls += 1
        if self.error:
            raise self.error
        return Reply(text=self.text, provider=self.name, model=self.model,
                     usage=Usage(prompt_tokens=self.tokens, completion_tokens=5))


def test_logs_every_call_with_its_prompt_and_usage():
    entries = []
    model = Model([FakeProvider('{"ok": true}')], sink=entries.append, budget=Budget())
    reply = model.complete("s1", [Message("user", "hi")], json_mode=True)
    assert reply.text == '{"ok": true}'
    assert entries[0]["stage"] == "s1"
    assert entries[0]["usage"]["prompt_tokens"] == 10
    assert entries[0]["messages"] == [{"role": "user", "content": "hi"}]
    assert entries[0]["ok"] is True


def test_falls_through_to_the_next_provider_on_quota():
    entries = []
    model = Model(
        [FakeProvider("", error=QuotaError("out of quota")), FakeProvider('{"ok": true}')],
        sink=entries.append,
        budget=Budget(),
    )
    reply = model.complete("s1", [Message("user", "hi")])
    assert reply.provider == "fake"
    assert entries[-1]["ok"] is True


def test_quota_on_every_provider_stops_with_quota():
    model = Model([FakeProvider("", error=QuotaError("out of quota"))], sink=lambda entry: None)
    with pytest.raises(QuotaError):
        model.complete("s1", [Message("user", "hi")])


def test_structured_answer_is_repaired_once():
    entries = []
    provider = FakeProvider('{"purpose": "too short"}')
    model = Model([provider], sink=entries.append, budget=Budget())
    schema = {"type": "object", "required": ["purpose", "n"], "properties": {"purpose": {"type": "string"}, "n": {"type": "integer"}}}
    with pytest.raises(Exception):
        model.complete_json("s1", "system", "user", schema, max_repairs=1)
    assert provider.calls == 2


def test_replay_serves_the_recorded_reply():
    entries = []
    messages = [Message("user", "hi")]
    digest = request_hash("s1", messages, True, 0.0)
    recorded = [{"request_hash": digest, "stage": "s1", "ok": True, "response_text": "hello",
                 "provider": "fake", "model": "model", "usage": {"prompt_tokens": 3, "completion_tokens": 1}}]
    live = Model([FakeProvider("hello")], sink=entries.append, budget=Budget())
    assert live.complete("s1", messages, json_mode=True).text == "hello"
    replay = Model(replay=ReplayLog(recorded), budget=Budget())
    assert replay.complete("s1", messages, json_mode=True).text == "hello"


def test_replay_refuses_a_call_the_log_does_not_hold():
    replay = Model(replay=ReplayLog([]), budget=Budget())
    with pytest.raises(ReplayDiverged):
        replay.complete("s1", [Message("user", "different")], json_mode=True)


def test_replay_refuses_a_mismatched_request():
    other = request_hash("s1", [Message("user", "other")], False, 0.0)
    recorded = [{"request_hash": other, "stage": "s1", "ok": True, "response_text": "x"}]
    replay = Model(replay=ReplayLog(recorded), budget=Budget())
    with pytest.raises(ReplayDiverged):
        replay.complete("s1", [Message("user", "hi")], json_mode=True)


def test_an_error_body_that_is_a_list_does_not_hide_the_reason():
    import urllib.error
    from io import BytesIO

    from repo_investigator.model.openai_compat import _detail

    error = urllib.error.HTTPError(
        "https://example.invalid", 503, "Service Unavailable", {}, BytesIO(b'[{"error": {"message": "try later"}}]')
    )
    assert "try later" in _detail(error)


class _StubResponse:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False


def _rate_limit(detail: str, headers: dict | None = None):
    import io
    import urllib.error

    body = json.dumps({"error": {"code": 429, "message": detail}}).encode("utf-8")
    return urllib.error.HTTPError("https://example.test/chat", 429, "Too Many Requests",
                                  headers or {}, io.BytesIO(body))


def _answer(answers: list):
    """Hand back the next answer, raising it when it is an error like urlopen would."""

    def urlopen(*args, **kwargs):
        item = answers.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return urlopen


def _ok():
    return _StubResponse({"model": "model", "choices": [{"message": {"content": '{"ok": true}'}}],
                          "usage": {"prompt_tokens": 3, "completion_tokens": 1}})


def test_a_rate_limited_call_waits_the_time_the_provider_asked_for(monkeypatch):
    from repo_investigator.model import openai_compat

    answers = [_rate_limit("Quota exceeded ... Please retry in 7.5s."), _ok()]
    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", _answer(answers))
    waits: list[float] = []
    provider = openai_compat.OpenAICompatProvider("gemini", "https://example.test", "key",
                                                  "model", sleep=waits.append)

    reply = provider.complete([Message("user", "hi")], temperature=0, json_mode=True)

    assert reply.text == '{"ok": true}'
    assert waits == [7.5]


def test_the_retry_after_header_wins_over_the_message(monkeypatch):
    from repo_investigator.model import openai_compat

    answers = [_rate_limit("Please retry in 60s.", {"Retry-After": "3"}), _ok()]
    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", _answer(answers))
    waits: list[float] = []
    provider = openai_compat.OpenAICompatProvider("gemini", "https://example.test", "key",
                                                  "model", sleep=waits.append)

    provider.complete([Message("user", "hi")], temperature=0, json_mode=False)

    assert waits == [3.0]


def test_a_rate_limit_that_does_not_clear_stops_with_quota(monkeypatch):
    from repo_investigator.model import openai_compat

    answers = [_rate_limit("quota exceeded, please retry in 1s.") for _ in range(3)]
    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", _answer(answers))
    waits: list[float] = []
    provider = openai_compat.OpenAICompatProvider("gemini", "https://example.test", "key",
                                                  "model", sleep=waits.append, quota_retries=2)

    with pytest.raises(QuotaError):
        provider.complete([Message("user", "hi")], temperature=0, json_mode=False)

    assert waits == [1.0, 1.0]


class _RefusesJsonMode:
    """A provider that refuses a structured request and takes the same prose."""

    name = "picky"
    provider_label = "picky:model"

    def __init__(self, text: str):
        self.text = text
        self.model = "model"
        self.modes: list[bool] = []

    def complete(self, messages, *, temperature, json_mode):
        self.modes.append(json_mode)
        if json_mode:
            raise ModelError("HTTP 503: this model is experiencing high demand")
        return Reply(text=self.text, provider=self.name, model=self.model,
                     usage=Usage(prompt_tokens=10, completion_tokens=5))


def test_a_refused_json_mode_is_asked_again_in_prose():
    provider = _RefusesJsonMode('```json {"purpose": "a ledger"}\n```')
    model = Model([provider], sink=lambda entry: None, budget=Budget())

    data, reply = model.complete_json("s1", "system", "user", {"purpose": "str"})

    assert data == {"purpose": "a ledger"}
    assert provider.modes == [True, False]
    assert reply.provider == "picky"


def test_an_answer_wrapped_in_prose_is_still_read():
    provider = _RefusesJsonMode('Here it is:\n```json {"purpose": "a ledger"}```\nHope that helps.')
    model = Model([provider], sink=lambda entry: None, budget=Budget())

    data, _ = model.complete_json("s1", "system", "user", {"purpose": "str"})

    assert data == {"purpose": "a ledger"}
