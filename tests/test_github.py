import http.client
import urllib.error

import pytest

from repo_investigator import github
from repo_investigator.github import GitHubClient, GitHubError


class FakeResponse:
    def __init__(self, body: bytes):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _client(monkeypatch, replies):
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append(request.full_url)
        reply = replies[min(len(calls) - 1, len(replies) - 1)]
        if isinstance(reply, Exception):
            raise reply
        return FakeResponse(reply)

    monkeypatch.setattr(github.urllib.request, "urlopen", fake_urlopen)
    return GitHubClient(token="x"), calls


def test_a_dropped_connection_is_retried_once(monkeypatch):
    client, calls = _client(monkeypatch, [http.client.RemoteDisconnected("closed"), b'{"ok": true}'])
    assert client.repo("Ghon4", "mal-ledger") == {"ok": True}
    assert len(calls) == 2


def test_a_connection_that_keeps_dropping_gives_a_sentence(monkeypatch):
    client, calls = _client(monkeypatch, [http.client.RemoteDisconnected("closed")])
    with pytest.raises(GitHubError) as caught:
        client.repo("Ghon4", "mal-ledger")
    assert "cannot reach the API" in str(caught.value)
    assert "after a retry" in str(caught.value)
    assert len(calls) == 2


def test_a_read_timeout_is_retried_once(monkeypatch):
    client, calls = _client(monkeypatch, [urllib.error.URLError(TimeoutError("timed out")), b'{"ok": true}'])
    assert client.repo("Ghon4", "mal-ledger") == {"ok": True}
    assert len(calls) == 2


def test_a_server_error_is_retried_once(monkeypatch):
    error = urllib.error.HTTPError("https://api.github.com", 502, "bad gateway", {}, None)
    client, calls = _client(monkeypatch, [error, b'{"ok": true}'])
    assert client.repo("Ghon4", "mal-ledger") == {"ok": True}
    assert len(calls) == 2


def test_a_missing_repository_is_not_retried(monkeypatch):
    error = urllib.error.HTTPError("https://api.github.com", 404, "not found", {}, None)
    client, calls = _client(monkeypatch, [error])
    with pytest.raises(GitHubError) as caught:
        client.repo("Ghon4", "nothing")
    assert "HTTP 404" in str(caught.value)
    assert len(calls) == 1


def test_a_github_error_is_the_tool_s_own_error():
    assert issubclass(GitHubError, github.InvestigatorError)
