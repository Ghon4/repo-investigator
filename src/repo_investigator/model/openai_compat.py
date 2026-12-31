"""Chat completions against an OpenAI-compatible endpoint, on the standard library."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable

from ..errors import ModelError, QuotaError
from .base import Message, Reply, Usage

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai"
GROQ_BASE = "https://api.groq.com/openai/v1"

_RETRY_HINT = re.compile(r"retry in ([0-9]+(?:\.[0-9]+)?)s", re.IGNORECASE)


def retry_after(detail: str, headers) -> float:
    """How long the provider asked us to wait before the next attempt."""
    header = (headers or {}).get("Retry-After")
    if header:
        try:
            return max(1.0, float(header))
        except (TypeError, ValueError):
            pass
    match = _RETRY_HINT.search(detail or "")
    if match:
        return max(1.0, float(match.group(1)))
    return 60.0


class OpenAICompatProvider:
    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str,
        model: str,
        timeout: int = 120,
        quota_retries: int = 2,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.quota_retries = quota_retries
        self._sleep = sleep or time.sleep

    @property
    def provider_label(self) -> str:
        return f"{self.name}:{self.model}"

    def complete(
        self,
        messages: list[Message],
        *,
        temperature: float,
        json_mode: bool,
    ) -> Reply:
        body: dict = {
            "model": self.model,
            "messages": [m.to_dict() for m in messages],
            "temperature": temperature,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "repo-investigator",
            },
            method="POST",
        )
        attempt = 0
        while True:
            attempt += 1
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                detail = _detail(exc)
                if exc.code == 429 or "quota" in detail.lower() or "rate limit" in detail.lower():
                    if attempt <= self.quota_retries:
                        self._sleep(retry_after(detail, exc.headers))
                        continue
                    raise QuotaError(f"HTTP {exc.code}: {detail}") from exc
                if exc.code >= 500 and attempt < 3:
                    time.sleep(2 * attempt)
                    continue
                raise ModelError(f"HTTP {exc.code}: {detail}") from exc
            except urllib.error.URLError as exc:
                if attempt < 3:
                    time.sleep(2 * attempt)
                    continue
                raise ModelError(f"connection failed: {exc.reason}") from exc
            except TimeoutError as exc:
                raise ModelError("the request timed out") from exc

        choices = payload.get("choices") or []
        if not choices:
            raise ModelError(f"no choices in the response: {json.dumps(payload)[:300]}")
        message = choices[0].get("message") or {}
        usage = payload.get("usage") or {}
        return Reply(
            text=message.get("content") or "",
            provider=self.name,
            model=payload.get("model") or self.model,
            usage=Usage(
                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=int(usage.get("completion_tokens") or 0),
            ),
        )


def _detail(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read().decode("utf-8", "replace")
    except Exception:
        return exc.reason or ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return raw[:600]
    if isinstance(payload, list):
        payload = payload[0] if payload else {}
    if not isinstance(payload, dict):
        return str(payload)[:600]
    error = payload.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or raw)[:600]
    return str(error or raw)[:600]
