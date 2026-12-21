from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, AwareDatetime, Field, JsonValue, StringConstraints

from flowcraft.workflows.schemas import Contract, Identifier

Text = Annotated[str, StringConstraints(min_length=1)]
Record = dict[str, JsonValue]
Records = list[Record]
Rows = list[list[JsonValue]]
Recipients = Annotated[list[Text], Field(min_length=1)]
Timestamp = AwareDatetime


def valid_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError("Choose a valid IANA time zone.") from error
    return value


Timezone = Annotated[str, AfterValidator(valid_timezone)]


class Condition(Contract):
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "exists", "contains"]
    left: JsonValue
    right: JsonValue = None


class ToolReference(Contract):
    node_type: Identifier
    operation: Identifier
    connection_id: Identifier | None = None
    require_approval: bool = True
    reviewer_user_ids: list[Identifier] = Field(default_factory=list)


Duration = Annotated[int, Field(ge=0, le=31_536_000)]
Branches = Annotated[list[Identifier], Field(min_length=2, max_length=8)]
