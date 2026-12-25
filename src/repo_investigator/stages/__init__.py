"""The stage runner. A stage either reaches its done-when condition or stops the run."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ..errors import GateFailed, InvestigatorError, StopRun
from ..runlog import Run


@dataclass
class Context:
    run: Run
    repo: str
    owner: str
    name: str
    sha: str | None = None
    model: object | None = None
    options: dict = field(default_factory=dict)

    def stage_json(self, stage: str, name: str, default=None):
        return self.run.read_json(f"stages/{stage}/{name}.json", default)

    def write_stage_json(self, stage: str, name: str, obj) -> str:
        rel = f"stages/{stage}/{name}.json"
        self.run.write_json(rel, obj)
        return rel

    def write_stage_text(self, stage: str, name: str, text: str) -> str:
        rel = f"stages/{stage}/{name}"
        self.run.write_text(rel, text)
        return rel


@dataclass
class StageOutcome:
    status: str
    reason: str | None = None
    outputs: list[str] = field(default_factory=list)
    checks: dict = field(default_factory=dict)


Stage = Callable[[Context], StageOutcome]


class Registry:
    def __init__(self) -> None:
        self._stages: dict[str, tuple[str, Stage]] = {}

    def add(self, name: str, title: str, stage: Stage) -> None:
        self._stages[name] = (title, stage)

    def title(self, name: str) -> str:
        return self._stages[name][0]

    def names(self) -> list[str]:
        return list(self._stages)

    def get(self, name: str) -> Stage:
        return self._stages[name][1]


registry = Registry()


def run_stage(name: str, context: Context, *, force: bool = False) -> StageOutcome:
    """Run one stage, record what happened, and never leave a failure unrecorded."""
    run = context.run
    if run.is_done(name) and not force:
        run.log(f"{name}: already done, skipped")
        return StageOutcome(status="done", reason="already done")
    run.log(f"{name}: {registry.title(name)}")
    stage = registry.get(name)
    try:
        outcome = stage(context)
    except StopRun as exc:
        run.log(f"{name}: stopped: {exc.reason}")
        run.mark_stage(name, "stopped", reason=exc.reason)
        run.set_outcome("stopped", f"{name}: {exc.reason}")
        return StageOutcome(status="stopped", reason=exc.reason)
    except GateFailed as exc:
        run.log(f"{name}: gate failed: {exc}")
        run.mark_stage(name, "failed", reason=str(exc))
        run.set_outcome("failed", f"{name}: {exc}")
        return StageOutcome(status="failed", reason=str(exc))
    except InvestigatorError as exc:
        run.log(f"{name}: error: {exc}")
        run.mark_stage(name, "failed", reason=str(exc))
        run.set_outcome("failed", f"{name}: {exc}")
        return StageOutcome(status="failed", reason=str(exc))
    except Exception as exc:  # a crash is still recorded, never silent
        run.log(f"{name}: crashed: {type(exc).__name__}: {exc}")
        run.mark_stage(name, "failed", reason=f"{type(exc).__name__}: {exc}")
        run.set_outcome("failed", f"{name}: crashed: {exc}")
        raise
    run.mark_stage(
        name, outcome.status, reason=outcome.reason, outputs=outcome.outputs,
        checks=outcome.checks,
    )
    if outcome.status != "done":
        run.set_outcome(outcome.status, f"{name}: {outcome.reason}")
    return outcome


def register_all() -> None:
    from . import s0_intake, s1_map, s2_pick, s3_prove, s4_red, s5_fix, s6_green, s7_package, s8_learn

    registry.add("s0", "Intake", s0_intake.run)
    registry.add("s1", "Map", s1_map.run)
    registry.add("s2", "Pick", s2_pick.run)
    registry.add("s3", "Prove", s3_prove.run)
    registry.add("s4", "Red", s4_red.run)
    registry.add("s5", "Fix", s5_fix.run)
    registry.add("s6", "Green", s6_green.run)
    registry.add("s7", "Package", s7_package.run)
    registry.add("s8", "Learn", s8_learn.run)
