"""GitHub's REST API over urllib. Read-only; the token is optional."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"


class GitHubError(Exception):
    pass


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
            raise GitHubError(f"HTTP {exc.code} on {path}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise GitHubError(f"cannot reach the API: {exc.reason}") from exc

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
