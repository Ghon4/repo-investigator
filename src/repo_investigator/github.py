"""GitHub's REST API over urllib. Read-only; the token is optional."""

from __future__ import annotations

import http.client
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from .errors import InvestigatorError

API = "https://api.github.com"


# a dropped connection, a read timeout and a truncated response all look like this
TRANSIENT = (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException)


class GitHubError(InvestigatorError):
    """The API could not be reached or refused the call. A sentence, never a traceback."""


class GitHubClient:
    def __init__(self, token: str | None = None, timeout: int = 30) -> None:
        self.token = (token if token is not None else os.environ.get("GITHUB_TOKEN", "")).strip()
        self.timeout = timeout

    def get(self, path: str, params: dict | None = None):
        url = API + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "repo-investigator",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(url, headers=headers)
        problem = ""
        for attempt in (1, 2):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = ""
                try:
                    detail = exc.read().decode("utf-8", "replace")[:200]
                except Exception:
                    pass
                if exc.code in (403, 429) and "rate limit" in detail.lower():
                    raise GitHubError(f"rate limited: {detail}") from exc
                problem = f"HTTP {exc.code} on {path}: {detail}"
                if exc.code < 500 or attempt == 2:
                    raise GitHubError(problem) from exc
            except TRANSIENT as exc:
                problem = f"cannot reach the API: {getattr(exc, 'reason', exc)}"
                if attempt == 2:
                    raise GitHubError(problem + " (after a retry)") from exc
        raise GitHubError(problem)

    def post(self, path: str, payload: dict | None = None):
        """A write call. Same retry rule as a read, so a blip cannot half-publish."""
        url = API + path
        body = json.dumps(payload or {}).encode("utf-8")
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "repo-investigator",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        problem = ""
        for attempt in (1, 2):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read().decode("utf-8")
                    return json.loads(raw) if raw.strip() else {}
            except urllib.error.HTTPError as exc:
                detail = ""
                try:
                    detail = exc.read().decode("utf-8", "replace")[:300]
                except Exception:
                    pass
                problem = f"HTTP {exc.code} on {path}: {detail}"
                if exc.code < 500 or attempt == 2:
                    raise GitHubError(problem) from exc
            except TRANSIENT as exc:
                problem = f"cannot reach the API: {getattr(exc, 'reason', exc)}"
                if attempt == 2:
                    raise GitHubError(problem + " (after a retry)") from exc
        raise GitHubError(problem)

    def repo(self, owner: str, name: str) -> dict:
        return self.get(f"/repos/{owner}/{name}")

    def license(self, owner: str, name: str) -> dict | None:
        try:
            return self.get(f"/repos/{owner}/{name}/license")
        except GitHubError:
            return None

    def labels(self, owner: str, name: str, limit: int = 100) -> list[dict]:
        try:
            return self.get(f"/repos/{owner}/{name}/labels", {"per_page": limit})
        except GitHubError:
            return []

    def merged_pulls(self, owner: str, name: str, wanted: int = 20) -> list[dict]:
        """The last merged pull requests, newest first, with their descriptions."""
        pulls: list[dict] = []
        page = 1
        while len(pulls) < wanted and page <= 5:
            try:
                batch = self.get(
                    f"/repos/{owner}/{name}/pulls",
                    {"state": "closed", "per_page": 100, "page": page, "sort": "updated", "direction": "desc"},
                )
            except GitHubError:
                break
            if not batch:
                break
            for pull in batch:
                if pull.get("merged_at"):
                    pulls.append(pull)
                    if len(pulls) >= wanted:
                        break
            page += 1
        return pulls

    def open_issues(self, owner: str, name: str, limit: int = 50) -> list[dict]:
        try:
            return self.get(
                f"/repos/{owner}/{name}/issues",
                {"state": "open", "per_page": limit, "sort": "updated"},
            )
        except GitHubError:
            return []
