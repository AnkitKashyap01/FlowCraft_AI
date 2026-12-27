from copy import deepcopy
from typing import Annotated

import httpx
from fastapi import APIRouter
from pydantic import Field, JsonValue, StringConstraints, ValidationError
from sqlalchemy import select

from flowcraft.ai.provider import provider_for
from flowcraft.api.dependencies import Config, CurrentUser, Db, WriteUser
from flowcraft.api.errors import ApiError
from flowcraft.api.workflows import (
    DraftCreate,
    DraftEdit,
    Revision,
    WorkflowView,
    create_workflow,
    edit_workflow,
    require_revision,
    validate_workflow,
    workflow_for,
)
from flowcraft.connectors.http import ProviderError
from flowcraft.connectors.models import Connection
from flowcraft.connectors.service import access_token, adapter_for, can_use, connection_for
from flowcraft.core.config import Settings
from flowcraft.workflows.catalog import OPERATIONS
from flowcraft.workflows.models import Workflow
from flowcraft.workflows.schemas import Contract, Graph, GraphName, Identifier, ValidationReport
from flowcraft.workspaces.access import Role, require_role

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["AI builder"])
Prompt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
STRUCTURAL_ERRORS = {
    "unknown_operation",
    "duplicate_node",
    "reserved_node_id",
    "cycle",
    "invalid_port",
    "missing_edge_node",
}
JSON_SCHEMA_TYPES = {"string", "number", "integer", "boolean", "object", "array", "null"}


class Generate(Contract):
    prompt: Prompt


class Revise(Revision):
    prompt: Prompt


class Proposal(Contract):
    name: GraphName | None = None
    graph: Graph
    clarification: str | None = Field(default=None, max_length=1000)


class Generated(Contract):
    workflow: WorkflowView
    clarification: str | None
    changed_node_ids: list[str]


class RevisionProposal(Revision):
    name: GraphName | None = None
    graph: Graph
    changed_node_ids: list[str]
    validation: ValidationReport
    clarification: str | None


class ResolveField(Revision):
    node_id: Identifier
    field: Identifier
    value: JsonValue


class ModelStatus(Contract):
    model: str | None


@router.get("/ai/model")
def model_status(
    workspace_id: str, principal: CurrentUser, db: Db, settings: Config
) -> ModelStatus:
    require_role(db, workspace_id, principal.user.id)
    try:
        provider_for(settings)
    except ApiError:
        return ModelStatus(model=None)
    return ModelStatus(
        model="Deterministic test model"
        if settings.llm_provider == "fixture"
        else settings.llm_model
    )


def context_for(db: Db, workspace_id: str, user_id: str, prompt: str, settings: Settings) -> dict:
    role = require_role(db, workspace_id, user_id, Role.EDITOR).role
    ready = db.scalars(
        select(Connection)
        .where(
            Connection.workspace_id == workspace_id,
            Connection.status == "ready",
        )
        .order_by(Connection.label, Connection.id)
    ).all()
    accessible = [item for item in ready if can_use(db, item, user_id, role)]
    connections = [{"id": item.id, "kind": item.kind, "label": item.label} for item in accessible]
    metadata = []
    if settings.llm_provider == "openai_compatible":
        query = prompt.casefold()
        for credential in accessible[:4]:
            resource = None
            if credential.kind == "google":
                resource = next(
                    (
                        kind
                        for token, kind in (
                            ("sheet", "spreadsheets"),
                            ("document", "documents"),
                            ("calendar", "calendars"),
                            ("folder", "folders"),
                        )
                        if token in query
                    ),
                    None,
                )
            elif credential.kind == "microsoft":
                resource = next(
                    (
                        kind
                        for token, kind in (
                            ("workbook", "drives"),
                            ("team", "teams"),
                            ("sharepoint", "sites"),
                        )
                        if token in query
                    ),
                    None,
                )
            if not resource:
                continue
            try:
                locked = connection_for(db, workspace_id, credential.id, lock=True)
                token = access_token(settings, locked)
                db.commit()
                with httpx.Client(timeout=4, trust_env=False) as client:
                    page = adapter_for(credential.kind, client, token).discover_resources(
                        resource, {}, None
                    )
                metadata.extend(
                    {"connection_id": credential.id, "kind": resource, **item}
                    for item in page["items"][:30]
                )
            except (ApiError, ProviderError, KeyError, TypeError, ValueError):
                db.rollback()
    return {
        "prompt": prompt,
        "connections": connections,
        "resources": metadata,
        "agent_output_schema_example": {
            "type": "object",
            "properties": {"summary": {"type": "string"}},
            "required": ["summary"],
            "additionalProperties": False,
        },
        "catalog": [
            {
                "type": op.node_type,
                "operation": op.name,
                "version": op.version,
                "ports": list(op.ports),
                "fields": list(op.input_fields),
                "required": [
                    name for name, (_, default) in op.input_fields.items() if default is ...
                ],
                "outputs": list(op.output_fields),
                "credential_type": op.credential,
            }
            for op in OPERATIONS.values()
        ],
    }


def parse_proposal(response: dict) -> Proposal:
    try:
        proposal = Proposal.model_validate(response)
    except ValidationError as error:
        raise ApiError(
            422, "invalid_ai_proposal", "The model returned an invalid workflow proposal."
        ) from error
    for node in proposal.graph.nodes:
        if node.type == "ai_agent":
            schema = schema_from_fields(node.config.get("output_schema"))
            if schema is not None:
                node.config["output_schema"] = schema
    return proposal


def schema_from_fields(value: JsonValue) -> dict | None:
    if not isinstance(value, list) or not value:
        return None
    properties: dict[str, dict[str, str]] = {}
    for field in value:
        if not isinstance(field, dict) or set(field) != {"name", "type"}:
            return None
        name, kind = field["name"], field["type"]
        if (
            not isinstance(name, str)
            or not name.strip()
            or name in properties
            or not isinstance(kind, str)
            or kind not in JSON_SCHEMA_TYPES
        ):
            return None
        properties[name] = {"type": kind}
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def check_proposal(db: Db, workspace_id: str, user_id: str, proposal: Proposal, workflow_id=None):
    workflow = Workflow(
        id=workflow_id,
        workspace_id=workspace_id,
        name=proposal.name or "Workflow proposal",
        graph=proposal.graph.model_dump(mode="json", by_alias=True),
    )
    report = validate_workflow(db, workflow, user_id)
    if any(issue.code in STRUCTURAL_ERRORS for issue in report.requirements):
        raise ApiError(
            422, "invalid_ai_graph", "The model proposed unsupported nodes or invalid wiring."
        )
    return report


@router.post("/ai/generate", status_code=201)
def generate(
    workspace_id: str, data: Generate, principal: WriteUser, db: Db, settings: Config
) -> Generated:
    context = context_for(db, workspace_id, principal.user.id, data.prompt, settings)
    proposal = parse_proposal(provider_for(settings).request("draft", context, 45))
    check_proposal(db, workspace_id, principal.user.id, proposal)
    created = create_workflow(
        workspace_id,
        DraftCreate(name=proposal.name or "Workflow proposal", graph=proposal.graph),
        principal,
        db,
    )
    return Generated(
        workflow=created,
        clarification=proposal.clarification,
        changed_node_ids=[node.id for node in proposal.graph.nodes],
    )


@router.post("/workflows/{workflow_id}/ai/revise")
def revise(
    workspace_id: str,
    workflow_id: str,
    data: Revise,
    principal: WriteUser,
    db: Db,
    settings: Config,
) -> RevisionProposal:
    context = context_for(db, workspace_id, principal.user.id, data.prompt, settings)
    workflow = workflow_for(db, workspace_id, workflow_id)
    require_revision(workflow, data.expected_revision)
    graph = Graph.model_validate(workflow.graph)
    context["graph"] = deepcopy(workflow.graph)
    context["graph"].pop("pinned_data", None)
    context["graph"].pop("notes", None)
    context["graph"].pop("settings", None)
    job = "revision" if graph.nodes else "draft"
    proposal = parse_proposal(provider_for(settings).request(job, context, 45))
    proposal.graph.notes = graph.notes
    proposal.graph.settings = graph.settings
    disabled = {node.id for node in graph.nodes if node.disabled}
    for node in proposal.graph.nodes:
        node.disabled = node.id in disabled
    proposal.graph.pinned_data = {
        node.id: graph.pinned_data[node.id]
        for node in proposal.graph.nodes
        if node.id in graph.pinned_data
    }
    report = check_proposal(db, workspace_id, principal.user.id, proposal, workflow.id)
    before = {node.id: node for node in graph.nodes}
    after = {node.id: node for node in proposal.graph.nodes}
    changed = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
    if graph.edges != proposal.graph.edges:
        changed.update(
            node_id
            for edge in graph.edges + proposal.graph.edges
            for node_id in (edge.source, edge.target)
        )
    return RevisionProposal(
        expected_revision=workflow.revision,
        name=proposal.name if job == "draft" else None,
        graph=proposal.graph,
        changed_node_ids=sorted(changed),
        validation=report,
        clarification=proposal.clarification,
    )


@router.post("/workflows/{workflow_id}/ai/resolve")
def resolve(
    workspace_id: str,
    workflow_id: str,
    data: ResolveField,
    principal: WriteUser,
    db: Db,
) -> WorkflowView:
    require_role(db, workspace_id, principal.user.id, Role.EDITOR)
    workflow = workflow_for(db, workspace_id, workflow_id)
    require_revision(workflow, data.expected_revision)
    graph = Graph.model_validate(workflow.graph)
    node = next((item for item in graph.nodes if item.id == data.node_id), None)
    if node is None:
        raise ApiError(404, "node_not_found", "The workflow node was not found.")
    operation = OPERATIONS.get((node.type, node.version, node.operation))
    if operation is None:
        raise ApiError(422, "unsupported_operation", "Select a supported operation.")
    if data.field == "connection_id" and operation.credential:
        if data.value is not None and not isinstance(data.value, str):
            raise ApiError(422, "invalid_connection", "Choose a saved connection.")
        node.connection_id = data.value
    elif data.field in operation.input_fields:
        node.config[data.field] = data.value
    else:
        raise ApiError(422, "invalid_configuration_field", "Choose a field from this operation.")
    try:
        graph = Graph.model_validate(graph.model_dump(mode="json", by_alias=True))
    except ValidationError as error:
        raise ApiError(
            422, "invalid_configuration_value", "Use a valid value for this operation field."
        ) from error
    return edit_workflow(
        workspace_id,
        workflow_id,
        DraftEdit(expected_revision=data.expected_revision, graph=graph),
        principal,
        db,
    )
