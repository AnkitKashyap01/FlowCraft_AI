from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, create_model

from flowcraft.workflows.schemas import Contract, Node, Reference

Category = Literal["trigger", "control", "programmable", "connector"]
Access = Literal["local", "read", "write"]
RESOURCE_FIELDS = {
    "spreadsheet_id": "spreadsheets",
    "folder_id": "folders",
    "calendar_id": "calendars",
    "document_id": "documents",
    "drive_id": "drives",
    "workbook_id": "workbooks",
    "table_id": "tables",
    "team_id": "teams",
    "channel_id": "channels",
    "site_id": "sites",
    "list_id": "lists",
    "board_id": "boards",
    "data_source_id": "data_sources",
    "project_key": "projects",
}
LABELS = {
    "gmail": "Gmail",
    "onedrive": "OneDrive",
    "github": "GitHub",
    "sharepoint": "SharePoint",
    "http_request": "HTTP Request",
    "smtp_email": "SMTP Email",
    "ai_agent": "AI Agent",
}


@dataclass(frozen=True)
class Operation:
    node_type: str
    input_fields: dict[str, tuple[Any, Any]]
    output_fields: dict[str, Any]
    category: Category = "control"
    name: str | None = None
    ports: tuple[str, ...] = ("main", "error")
    credential: str | None = None
    access: Access = "local"
    timeout_seconds: int = 30
    version: int = 1
    config: type[BaseModel] = field(init=False)
    output: type[BaseModel] = field(init=False)
    mapped_config: type[BaseModel] = field(init=False)

    def __post_init__(self):
        stem = "".join(
            word.title() for word in (self.node_type + "_" + (self.name or "")).split("_")
        )
        object.__setattr__(
            self, "config", create_model(stem + "Config", __base__=Contract, **self.input_fields)
        )
        object.__setattr__(
            self,
            "mapped_config",
            create_model(
                stem + "MappedConfig",
                __base__=Contract,
                **{
                    name: (kind | Reference, default)
                    for name, (kind, default) in self.input_fields.items()
                },
            ),
        )
        object.__setattr__(
            self,
            "output",
            create_model(
                stem + "Output",
                __base__=Contract,
                **{name: (kind, ...) for name, kind in self.output_fields.items()},
            ),
        )

    @property
    def key(self) -> tuple[str, int, str | None]:
        return self.node_type, self.version, self.name

    @property
    def label(self) -> str:
        return LABELS.get(self.node_type, self.node_type.replace("_", " ").title())

    @property
    def retry_attempts(self) -> int:
        return 3 if self.access == "read" else 1

    def output_ports(self, node: Node) -> tuple[str, ...]:
        if self.node_type == "parallel_split":
            names = node.config.get("branches")
            if isinstance(names, list):
                return tuple(name for name in names if isinstance(name, str))
        return self.ports


class OperationView(Contract):
    node_type: str
    label: str
    version: int
    operation: str | None
    category: Category
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    ports: list[str]
    credential_type: str | None
    access: Access
    timeout_seconds: int
    retry_attempts: int
    resource_pickers: dict[str, str]

    @classmethod
    def from_operation(cls, operation: Operation):
        return cls(
            node_type=operation.node_type,
            label=operation.label,
            version=operation.version,
            operation=operation.name,
            category=operation.category,
            input_schema=operation.mapped_config.model_json_schema(),
            output_schema=operation.output.model_json_schema(),
            ports=list(operation.ports),
            credential_type=operation.credential,
            access=operation.access,
            timeout_seconds=operation.timeout_seconds,
            retry_attempts=operation.retry_attempts,
            resource_pickers={
                name: RESOURCE_FIELDS[name]
                for name in operation.input_fields
                if name in RESOURCE_FIELDS
            },
        )


def required(**fields):
    return {field: (kind, ...) for field, kind in fields.items()}


def optional(**fields):
    return {field: (kind | None, None) for field, kind in fields.items()}
