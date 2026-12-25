"""S8 Publish: open the pull request on his own repositories.

The tool acts inside the repository it investigates, using that repository's own
workflow token. No long-lived credential is stored anywhere. The price is that a
pull request opened with a workflow's GITHUB_TOKEN starts no workflows of its
own, so the test run is dispatched on the branch first and linked in the body.
"""

from __future__ import annotations

import base64
import subprocess
import time
from pathlib import Path

from .errors import InvestigatorError

OWN_OWNER = "ghon4"
WORKFLOWS = ".github/workflows"


class PublishRefused(InvestigatorError):
    """The tool will not open this pull request, and says why."""


def ensure_own_repo(owner: str) -> None:
    if owner.strip().lower() != OWN_OWNER:
        raise PublishRefused(
            f"{owner} is not his own repository, so the run keeps the patch; "
            "a pull request outside his repos is his to open"
        )


def workflow_settings(client, owner: str, name: str) -> dict:
    """How the repository treats its own workflow token."""
    data = client.get(f"/repos/{owner}/{name}/actions/permissions/workflow") or {}
    return {
        "default": data.get("default_workflow_permissions") or "unknown",
        "can_open_pull_requests": bool(data.get("can_approve_pull_request_reviews")),
    }


def require_pull_request_permission(client, owner: str, name: str) -> dict:
    """A workflow can grant itself contents: write, but only this setting lets it open a PR.

    The repository's default permission does not stop a workflow that asks for
    write in its own file; the pull request switch does.
    """
    settings = workflow_settings(client, owner, name)
    if not settings["can_open_pull_requests"]:
        raise PublishRefused(
            f"{owner}/{name} does not let its workflow token open pull requests "
            f"(default permission {settings['default']}); that setting is his to change, not the tool's"
        )
    return settings


OWN_WORKFLOW = "investigate.yml"


def dispatchable_workflows(client, owner: str, name: str, *, skip: str = OWN_WORKFLOW) -> list[dict]:
    """The repo's own workflows that can be started by hand, never the tool's own."""
    found: list[dict] = []
    try:
        listing = client.get(f"/repos/{owner}/{name}/contents/{WORKFLOWS}")
    except InvestigatorError:
        return found
    if not isinstance(listing, list):
        return found
    for entry in listing:
        path = entry.get("path") or ""
        if not path.endswith((".yml", ".yaml")) or Path(path).name == skip:
            continue
        try:
            blob = client.get(f"/repos/{owner}/{name}/contents/{path}")
            text = base64.b64decode((blob or {}).get("content") or "").decode("utf-8", "replace")
        except InvestigatorError:
            continue
        if "workflow_dispatch" in text:
            found.append({"path": path, "name": Path(path).stem})
    return found


def duplicate_search(client, owner: str, name: str, terms: list[str]) -> dict:
    """Open and closed issues and pull requests that mention the same thing."""
    query = f"repo:{owner}/{name} " + " ".join(f'"{term}"' for term in terms[:3])
    try:
        data = client.get("/search/issues", {"q": query, "per_page": 20, "state": "all"})
    except InvestigatorError as exc:
        return {"status": "unavailable", "reason": str(exc), "matches": []}
    matches = [
        {"number": item.get("number"), "title": item.get("title"), "state": item.get("state")}
        for item in (data or {}).get("items") or []
    ]
    return {"status": "checked", "query": query, "matches": matches}


def commit_branch(root: Path, base_sha: str, branch: str, subject: str, author: dict) -> str:
    """The fix as one commit on its own branch, in his name."""
    def git(*args: str) -> str:
        result = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True)
        if result.returncode != 0:
            raise PublishRefused(f"git {args[0]} failed: {(result.stderr or '').strip()[:300]}")
        return result.stdout.strip()

    git("checkout", "-q", "-B", branch, base_sha)
    git("add", "-A")
    identity = ["-c", f"user.name={author['name']}", "-c", f"user.email={author['email']}"]
    subprocess.run(
        ["git", *identity, "commit", "-q", "-m", subject], cwd=str(root), check=True,
        capture_output=True, text=True,
    )
    return git("rev-parse", "HEAD")


def push_branch(root: Path, branch: str, repo: str, token: str) -> None:
    url = f"https://x-access-token:{token}@github.com/{repo}.git"
    result = subprocess.run(
        ["git", "push", "-q", url, f"HEAD:{branch}"], cwd=str(root), capture_output=True, text=True
    )
    if result.returncode != 0:
        raise PublishRefused(f"the push failed: {(result.stderr or '').strip()[:300]}")


def dispatch(client, owner: str, name: str, workflow: str, ref: str) -> None:
    client.post(f"/repos/{owner}/{name}/actions/workflows/{workflow}/dispatches", {"ref": ref})


def wait_for_run(client, owner: str, name: str, ref: str, *, timeout: int = 900, sleep: int = 10) -> dict:
    """The dispatched run on that branch, once it finishes."""
    waited = 0
    while waited <= timeout:
        runs = client.get(
            f"/repos/{owner}/{name}/actions/runs",
            {"branch": ref, "event": "workflow_dispatch", "per_page": 5},
        )
        for run in (runs or {}).get("workflow_runs") or []:
            if run.get("status") == "completed":
                return {
                    "conclusion": run.get("conclusion"),
                    "url": run.get("html_url"),
                    "name": run.get("name"),
                }
        time.sleep(sleep)
        waited += sleep
    return {"conclusion": "timed out", "url": "", "name": ""}


def open_pull_request(client, owner: str, name: str, *, head: str, base: str, title: str, body: str) -> dict:
    data = client.post(
        f"/repos/{owner}/{name}/pulls", {"title": title, "head": head, "base": base, "body": body}
    )
    return {"number": (data or {}).get("number"), "url": (data or {}).get("html_url")}
