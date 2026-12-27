from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=r"^[\w-]+$")]
GraphName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Reference(Contract):
    path: str = Field(alias="$ref", pattern=r"^[\w-]+(?:\.[\w-]+)+$", max_length=512)


class Node(Contract):
    id: Identifier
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


class Graph(Contract):
    schema_version: Literal[1] = 1
    nodes: list[Node] = Field(default_factory=list, max_length=100)
    edges: list[Edge] = Field(default_factory=list, max_length=2000)
    layout: dict[Identifier, Position] = Field(default_factory=dict, max_length=100)


class Requirement(Contract):
    code: str
    message: str
    node_id: str | None = None
    field: str | None = None


class ValidationReport(Contract):
    ready: bool
    requirements: list[Requirement]
