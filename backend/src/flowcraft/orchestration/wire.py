from dataclasses import dataclass, field


@dataclass(frozen=True)
class PlannedStep:
    node_id: str
    node_type: str
    incoming: list[tuple[str, str]]
    timeout_seconds: int
    attempts: int
    handler: str = "flowcraft.step"
    queue: str | None = None
    join_split: str | None = None
    branch_member: bool = False


@dataclass(frozen=True)
class Plan:
    steps: list[PlannedStep]
    max_concurrency: int = 8
    reused: dict[str, tuple[str, list[str]]] = field(default_factory=dict)
    timeout_seconds: int | None = None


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
    routes: list[str] = field(default_factory=list)
    resume_at: str | None = None
    approval_id: str | None = None
    child_ids: list[str] = field(default_factory=list)
    concurrency: int = 1
    tool_node_id: str | None = None
    tool_queue: str | None = None


@dataclass(frozen=True)
class FinishRequest:
    run_id: str
    status: str
    code: str | None = None
