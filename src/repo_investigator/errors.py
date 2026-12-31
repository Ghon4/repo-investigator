"""Exceptions that carry a stage name and a reason the run folder can record."""


class InvestigatorError(Exception):
    """Base class for everything this tool raises on purpose."""


class GateFailed(InvestigatorError):
    """A stage's done-when condition was not met."""


class StopRun(InvestigatorError):
    """The run stops here and the reason is written down."""

    def __init__(self, stage: str, reason: str) -> None:
        super().__init__(f"{stage}: {reason}")
        self.stage = stage
        self.reason = reason


class ModelError(InvestigatorError):
    """A model call failed for a reason that is not quota."""


class QuotaError(ModelError):
    """A provider refused on quota after the wait it asked for. The run stops."""


class BudgetExceeded(InvestigatorError):
    """A per-run cap from D9 was hit."""


class ReplayDiverged(InvestigatorError):
    """A replayed run asked for a model call the log does not hold."""
