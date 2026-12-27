from dataclasses import dataclass


@dataclass(frozen=True)
class PlannedStep:
    node_id: str
    node_type: str
    incoming: list[tuple[str, str]]
    timeout_seconds: int
    attempts: int
    handler: str = "flowcraft.step"
    queue: str | None = None


@dataclass(frozen=True)
class Plan:
    steps: list[PlannedStep]


@dataclass(frozen=True)
class StepRequest:
    run_id: str
    node_id: str
    active_parents: list[str]


@dataclass(frozen=True)
class StepOutcome:
    port: str | None
    aborted: bool = False
    review_required: bool = False


@dataclass(frozen=True)
class FinishRequest:
    run_id: str
    status: str
    code: str | None = None
