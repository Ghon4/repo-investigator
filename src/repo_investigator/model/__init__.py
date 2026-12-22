"""Builds the model the run uses, from the environment or from a recorded log."""

from __future__ import annotations

import os

from ..budget import Budget
from .base import Message, Model, Reply, ReplayLog, Usage
from .openai_compat import GEMINI_BASE, GROQ_BASE, OpenAICompatProvider

DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_FALLBACK_MODEL = "llama-3.3-70b-versatile"


def build_providers() -> list[OpenAICompatProvider]:
    providers: list[OpenAICompatProvider] = []
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key:
        providers.append(
            OpenAICompatProvider(
                "gemini",
                os.environ.get("RI_GEMINI_BASE", GEMINI_BASE),
                gemini_key,
                os.environ.get("RI_MODEL", DEFAULT_MODEL),
            )
        )
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    if groq_key:
        providers.append(
            OpenAICompatProvider(
                "groq",
                os.environ.get("RI_GROQ_BASE", GROQ_BASE),
                groq_key,
                os.environ.get("RI_FALLBACK_MODEL", DEFAULT_FALLBACK_MODEL),
            )
        )
    return providers


def build_model(sink=None, budget: Budget | None = None, replay: ReplayLog | None = None) -> Model:
    if replay is not None:
        return Model(sink=sink, budget=budget or Budget(), replay=replay)
    return Model(providers=build_providers(), sink=sink, budget=budget or Budget())


__all__ = [
    "Message",
    "Model",
    "Reply",
    "ReplayLog",
    "Usage",
    "build_model",
    "build_providers",
    "DEFAULT_MODEL",
]
