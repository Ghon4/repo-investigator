"""Per-run caps. D9: 40 model calls and 250k input tokens, then the run stops."""

from __future__ import annotations

from dataclasses import dataclass, asdict

from .errors import BudgetExceeded

DEFAULT_MAX_CALLS = 40
DEFAULT_MAX_INPUT_TOKENS = 250_000


@dataclass
class Budget:
    max_calls: int = DEFAULT_MAX_CALLS
    max_input_tokens: int = DEFAULT_MAX_INPUT_TOKENS
    used_calls: int = 0
    used_input_tokens: int = 0

    def reserve(self) -> None:
        if self.used_calls + 1 > self.max_calls:
            raise BudgetExceeded(
                f"model call cap reached ({self.used_calls}/{self.max_calls})"
            )

    def charge(self, prompt_tokens: int, completion_tokens: int = 0) -> None:
        self.used_calls += 1
        self.used_input_tokens += max(0, int(prompt_tokens or 0))
        if self.used_input_tokens > self.max_input_tokens:
            raise BudgetExceeded(
                "input token cap reached "
                f"({self.used_input_tokens}/{self.max_input_tokens})"
            )

    def remaining_calls(self) -> int:
        return max(0, self.max_calls - self.used_calls)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "Budget":
        data = data or {}
        return cls(
            max_calls=int(data.get("max_calls", DEFAULT_MAX_CALLS)),
            max_input_tokens=int(
                data.get("max_input_tokens", DEFAULT_MAX_INPUT_TOKENS)
            ),
            used_calls=int(data.get("used_calls", 0)),
            used_input_tokens=int(data.get("used_input_tokens", 0)),
        )
