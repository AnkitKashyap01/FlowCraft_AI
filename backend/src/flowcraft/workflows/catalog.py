from typing import Annotated, Literal

from pydantic import Field, JsonValue

from flowcraft.workflows.connector_catalog import CONNECTOR_OPERATIONS
from flowcraft.workflows.node_types import (
    Branches,
    Condition,
    Duration,
    Record,
    Text,
    Timestamp,
    Timezone,
    ToolReference,
)
from flowcraft.workflows.operation import Operation
from flowcraft.workflows.operation import optional as opt
from flowcraft.workflows.operation import required as req

LOCAL_OPERATIONS = [
    Operation(
        "manual_trigger", {}, {"payload": JsonValue, "run_id": Text}, "trigger", ports=("main",)
    ),
    Operation(
        "schedule_trigger",
        {**req(cron=Text, timezone=Timezone), "overlap": (Literal["skip"], "skip")},
        {"scheduled_at": Timestamp, "timezone": Timezone},
        "trigger",
        ports=("main",),
    ),
    Operation(
        "webhook_trigger",
        {**req(signing_connection_id=Text), "delivery_id_header": (Text, "X-Delivery-ID")},
        {"body": JsonValue, "query": Record, "delivery_id": Text},
        "trigger",
        ports=("main",),
    ),
    Operation(
        "if", req(condition=Condition), {"record": JsonValue}, ports=("true", "false", "error")
    ),
    Operation(
        "filter",
        req(items=list[JsonValue], condition=Condition),
        {"items": list[JsonValue], "matched_count": int},
    ),
    Operation(
        "set_fields",
        {**req(fields=Record), "mode": (Literal["merge", "replace"], "merge")},
        {"record": Record},
    ),
    Operation(
        "for_each",
        {
            **req(items=list[JsonValue], body_workflow_version_id=Text),
            "max_items": (Annotated[int, Field(ge=1, le=1000)], 1000),
            "concurrency": (Annotated[int, Field(ge=1, le=8)], 4),
        },
        {"results": list[JsonValue], "item_count": int},
    ),
    Operation(
        "parallel_split", req(branches=Branches, join_node_id=Text), {"record": JsonValue}, ports=()
    ),
    Operation(
        "join",
        {**req(split_node_id=Text), "failure_policy": (Literal["fail", "collect"], "fail")},
        {"branches": Record},
    ),
    Operation(
        "wait",
        {
            **req(mode=Literal["duration", "until"]),
            **opt(seconds=Duration, resume_at=Timestamp),
        },
        {"record": JsonValue, "resumed_at": Timestamp},
    ),
    Operation(
        "approval",
        {
            **req(
                title=Text,
                reviewer_user_ids=Annotated[list[Text], Field(min_length=1)],
                review=Record,
            ),
            "expires_in_seconds": (Annotated[int, Field(ge=1, le=86400)], 86400),
        },
        {"review": Record, "reviewer_user_id": str | None, "note": str | None},
        ports=("approved", "rejected", "expired"),
    ),
    Operation("subworkflow", req(workflow_version_id=Text, input=Record), {"result": JsonValue}),
    Operation(
        "code",
        {
            **req(source=Annotated[str, Field(min_length=1, max_length=32000)], input=JsonValue),
            "timeout_ms": (Annotated[int, Field(ge=1, le=5000)], 1000),
        },
        {"result": JsonValue},
        "programmable",
    ),
    Operation(
        "ai_agent",
        {
            **req(task=Text, input=Record, output_schema=Record),
            "tools": (list[ToolReference], []),
            "max_steps": (Annotated[int, Field(ge=1, le=12)], 6),
            "timeout_seconds": (Annotated[int, Field(ge=1, le=180)], 60),
        },
        {},
        "programmable",
        timeout_seconds=180,
    ),
]

OPERATIONS = {operation.key: operation for operation in (*LOCAL_OPERATIONS, *CONNECTOR_OPERATIONS)}
