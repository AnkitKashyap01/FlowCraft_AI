import json
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, field_validator

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=r"^[\w-]+$")]
GraphName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Reference(Contract):
    path: str = Field(alias="$ref", pattern=r"^[\w-]+(?:\.[\w-]+)+$", max_length=512)


class Node(Contract):
    id: Identifier
    display_name: GraphName | None = None
    disabled: bool = False
    type: Identifier
    version: int = Field(ge=1)
    operation: Identifier | None = None
    connection_id: Identifier | None = None
    config: dict[str, JsonValue]


class Edge(Contract):
    source: Identifier = Field(alias="from")
    port: Identifier
    target: Identifier = Field(alias="to")


class Position(Contract):
    x: float
    y: float


class CanvasNote(Position):
    text: str = Field(default="", max_length=4000)
    color: Literal["amber", "mint", "blue", "rose"] = "amber"


class WorkflowSettings(Contract):
    timezone: str | None = None
    timeout_seconds: int | None = Field(default=None, ge=1)
    error_workflow_id: Identifier | None = None
    execution_data: Literal["all", "failed_only", "none"] = "all"

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value):
        if value is not None:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError) as error:
                raise ValueError("Choose a valid IANA time zone.") from error
        return value


class Graph(Contract):
    schema_version: Literal[1] = 1
    nodes: list[Node] = Field(default_factory=list, max_length=100)
    edges: list[Edge] = Field(default_factory=list, max_length=2000)
    layout: dict[Identifier, Position] = Field(default_factory=dict, max_length=100)
    pinned_data: dict[Identifier, JsonValue] = Field(default_factory=dict, max_length=100)
    notes: dict[Identifier, CanvasNote] = Field(default_factory=dict, max_length=100)
    settings: WorkflowSettings = Field(default_factory=WorkflowSettings)

    @field_validator("pinned_data")
    @classmethod
    def bound_pinned_data(cls, value):
        if len(json.dumps(value, ensure_ascii=False).encode()) > 256 * 1024:
            raise ValueError("Workflow test data must fit within 256 KiB.")
        return value


class Requirement(Contract):
    code: str
    message: str
    node_id: str | None = None
    field: str | None = None


class ValidationReport(Contract):
    ready: bool
    requirements: list[Requirement]
