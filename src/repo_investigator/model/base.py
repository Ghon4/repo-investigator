"""Model calls: one interface, one log entry per call, replay from the log."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

from ..budget import Budget
from ..errors import BudgetExceeded, ModelError, QuotaError, ReplayDiverged
from .validate import validate


@dataclass(frozen=True)
class Message:
    role: str
    content: str

    def to_dict(self) -> dict:
        return {"role": self.role, "content": self.content}


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def to_dict(self) -> dict:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
        }


@dataclass
class Reply:
    text: str
    provider: str
    model: str
    usage: Usage = field(default_factory=Usage)
    latency_ms: int = 0


class Provider(Protocol):
    name: str
    model: str

    def complete(
        self,
        messages: list[Message],
        *,
        temperature: float,
        json_mode: bool,
    ) -> Reply: ...


def request_hash(stage: str, messages: list[Message], json_mode: bool, temperature: float) -> str:
    payload = json.dumps(
        {
            "stage": stage,
            "messages": [m.to_dict() for m in messages],
            "json_mode": json_mode,
            "temperature": temperature,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ReplayLog:
    """Serves recorded replies in order and refuses a call the log does not hold."""

    def __init__(self, entries: list[dict]) -> None:
        self._entries = [e for e in entries if e.get("ok", True)]
        self._index = 0

    def __len__(self) -> int:
        return len(self._entries)

    def lookup(self, digest: str, stage: str) -> dict:
        if self._index >= len(self._entries):
            raise ReplayDiverged(
                f"{stage}: the log has no reply left for this call "
                f"(hash {digest[:12]})"
            )
        entry = self._entries[self._index]
        if entry.get("request_hash") != digest:
            raise ReplayDiverged(
                f"{stage}: reply {self._index + 1} in the log answers a different "
                f"request (log {str(entry.get('request_hash'))[:12]}, "
                f"asked {digest[:12]})"
            )
        self._index += 1
        return entry

    def consumed(self) -> bool:
        return self._index == len(self._entries)

    def remaining(self) -> int:
        return len(self._entries) - self._index


class AnswerCache:
    """Answers recorded by an earlier run, matched by the hash of the request."""

    def __init__(self, entries: list[dict]) -> None:
        self._by_hash: dict[str, list[dict]] = {}
        for entry in entries:
            if not entry.get("ok", True):
                continue
            self._by_hash.setdefault(entry.get("request_hash", ""), []).append(entry)
        self.used = 0

    def take(self, digest: str) -> dict | None:
        queue = self._by_hash.get(digest)
        if not queue:
            return None
        self.used += 1
        return queue.pop(0)

    def size(self) -> int:
        return sum(len(queue) for queue in self._by_hash.values())


class Model:
    """Routes a call to the first provider that answers, and logs what happened."""

    def __init__(
        self,
        providers: list[Provider] | None = None,
        *,
        sink: Callable[[dict], None] | None = None,
        budget: Budget | None = None,
        replay: ReplayLog | None = None,
        cache: AnswerCache | None = None,
    ) -> None:
        self.providers = providers or []
        self.sink = sink
        self.budget = budget or Budget()
        self.replay = replay
        self.cache = cache
        self._seq = 0

    @property
    def label(self) -> str:
        if self.replay is not None:
            return "replay"
        if not self.providers:
            return "none"
        return f"{self.providers[0].provider_label}"

    def complete(
        self,
        stage: str,
        messages: list[Message],
        *,
        json_mode: bool = False,
        temperature: float = 0.0,
    ) -> Reply:
        digest = request_hash(stage, messages, json_mode, temperature)
        if self.replay is not None:
            entry = self.replay.lookup(digest, stage)
            return Reply(
                text=entry.get("response_text", ""),
                provider=entry.get("provider", "replay"),
                model=entry.get("model", ""),
                usage=Usage(
                    prompt_tokens=int((entry.get("usage") or {}).get("prompt_tokens", 0)),
                    completion_tokens=int((entry.get("usage") or {}).get("completion_tokens", 0)),
                ),
                latency_ms=0,
            )

        if self.cache is not None:
            recorded = self.cache.take(digest)
            if recorded is not None:
                reply = Reply(
                    text=recorded.get("response_text", ""),
                    provider=recorded.get("provider") or "",
                    model=recorded.get("model") or "",
                    usage=Usage(
                        prompt_tokens=int((recorded.get("usage") or {}).get("prompt_tokens", 0)),
                        completion_tokens=int((recorded.get("usage") or {}).get("completion_tokens", 0)),
                    ),
                )
                self._record(
                    stage=stage, messages=messages, digest=digest, json_mode=json_mode,
                    temperature=temperature, ok=True, reply=reply, latency_ms=0,
                    error=None, source="recorded",
                )
                return reply

        if not self.providers:
            raise ModelError(
                "no model provider is configured; set GEMINI_API_KEY (or GROQ_API_KEY)"
            )

        self.budget.reserve()
        errors: list[str] = []
        for provider in self.providers:
            started = time.monotonic()
            try:
                reply = provider.complete(
                    messages, temperature=temperature, json_mode=json_mode
                )
            except QuotaError as exc:
                errors.append(f"{provider.name}: quota: {exc}")
                continue
            except ModelError as exc:
                errors.append(f"{provider.name}: {exc}")
                continue
            latency_ms = int((time.monotonic() - started) * 1000)
            self.budget.charge(reply.usage.prompt_tokens, reply.usage.completion_tokens)
            self._record(
                stage=stage,
                messages=messages,
                digest=digest,
                json_mode=json_mode,
                temperature=temperature,
                ok=True,
                reply=reply,
                latency_ms=latency_ms,
                error=None,
                source="live",
            )
            return reply

        self._record(
            stage=stage,
            messages=messages,
            digest=digest,
            json_mode=json_mode,
            temperature=temperature,
            ok=False,
            reply=None,
            latency_ms=0,
            error="; ".join(errors),
            source="live",
        )
        if errors and all("quota" in error for error in errors):
            raise QuotaError("; ".join(errors))
        raise ModelError("; ".join(errors))

    def complete_json(
        self,
        stage: str,
        system: str,
        user: str,
        schema: dict,
        *,
        max_repairs: int = 1,
    ) -> tuple[dict, Reply]:
        """Ask for one JSON object, check it against the schema, allow repairs."""
        instruction = (
            "Answer with one JSON object and nothing else. It must match this "
            "schema:\n" + json.dumps(schema, indent=2)
        )
        messages = [
            Message("system", system.strip() + "\n\n" + instruction),
            Message("user", user),
        ]
        last_problems: list[str] = []
        last_reply: Reply | None = None
        for attempt in range(max_repairs + 1):
            reply = self._ask_for_json(stage, messages)
            last_reply = reply
            data, parse_error = _loads(reply.text)
            if parse_error is None:
                problems = validate(data, schema)
                if not problems:
                    return data, reply
                last_problems = problems
            else:
                last_problems = [parse_error]
            if attempt < max_repairs:
                messages = messages + [
                    Message("assistant", reply.text),
                    Message(
                        "user",
                        "That answer was rejected for these reasons:\n"
                        + "\n".join(f"- {problem}" for problem in last_problems[:10])
                        + "\nSend the corrected JSON object only.",
                    ),
                ]
        raise ModelError(
            "structured answer failed validation: " + "; ".join(last_problems[:5])
        )

    def _ask_for_json(self, stage: str, messages: list[Message]) -> Reply:
        """Ask in JSON mode, and ask in prose when the provider refuses that.

        A provider can refuse a structured request for reasons that have nothing
        to do with the question: Gemini answers 503 to some payloads in
        json_object mode and takes the same payload as prose. The answer is
        parsed out of the prose rather than stopping the run.
        """
        try:
            return self.complete(stage, messages, json_mode=True, temperature=0.0)
        except QuotaError:
            raise
        except ModelError:
            return self.complete(stage, messages, json_mode=False, temperature=0.0)

    def _record(
        self,
        *,
        stage: str,
        messages: list[Message],
        digest: str,
        json_mode: bool,
        temperature: float,
        ok: bool,
        reply: Reply | None,
        latency_ms: int,
        error: str | None,
        source: str = "live",
    ) -> None:
        self._seq += 1
        entry = {
            "seq": self._seq,
            "stage": stage,
            "source": source,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "provider": reply.provider if reply else None,
            "model": reply.model if reply else None,
            "temperature": temperature,
            "json_mode": json_mode,
            "messages": [m.to_dict() for m in messages],
            "request_hash": digest,
            "ok": ok,
            "response_text": reply.text if reply else "",
            "usage": (reply.usage.to_dict() if reply else {"prompt_tokens": 0, "completion_tokens": 0}),
            "latency_ms": latency_ms,
            "cost_usd": 0.0,
            "error": error,
        }
        if self.sink is not None:
            self.sink(entry)


def _loads(text: str) -> tuple[dict, str | None]:
    stripped = (text or "").strip()
    candidates = [stripped]
    unfenced = _unfenced(stripped)
    if unfenced and unfenced not in candidates:
        candidates.append(unfenced)
    braced = _braced(stripped)
    if braced and braced not in candidates:
        candidates.append(braced)
    problem = "not valid JSON"
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError as exc:
            problem = f"not valid JSON: {exc}"
            continue
        if not isinstance(data, dict):
            return {}, "the answer is not a JSON object"
        return data, None
    return {}, problem


def _unfenced(text: str) -> str | None:
    """The body of a fenced block, with or without the tag on its own line."""
    start = text.find("```")
    if start == -1:
        return None
    rest = text[start + 3 :]
    if rest[:4].lower().startswith("json"):
        rest = rest[4:]
    end = rest.find("```")
    if end != -1:
        rest = rest[:end]
    return rest.strip()


def _braced(text: str) -> str | None:
    """The outermost object in a reply that wrapped it in prose or a fence."""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    return text[start : end + 1]
