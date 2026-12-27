from datetime import datetime

from fastapi import APIRouter
from pydantic import ConfigDict, Field, model_validator
from sqlalchemy import desc, func, select, update
from sqlalchemy.orm import Session

from flowcraft.ai.provider import provider_for
from flowcraft.api.dependencies import CurrentUser, Db, WriteUser
from flowcraft.api.errors import ApiError
from flowcraft.connectors.service import binding_check
from flowcraft.core.config import Settings
from flowcraft.db.models import Membership
from flowcraft.orchestration.models import Trigger
from flowcraft.orchestration.store import (
    error_handler_version,
    sync_trigger,
    trigger_binding_issues,
    trigger_for,
)
from flowcraft.workflows.catalog import OPERATIONS
from flowcraft.workflows.models import Workflow, WorkflowVersion
from flowcraft.workflows.operation import Operation, OperationView
from flowcraft.workflows.schemas import (
    Contract,
    Graph,
    GraphName,
    Node,
    Requirement,
    ValidationReport,
)
from flowcraft.workflows.validation import binding_issues, validate_graph
from flowcraft.workspaces.access import Role, require_role

catalog_router = APIRouter(prefix="/catalog", tags=["catalog"])
router = APIRouter(prefix="/workspaces/{workspace_id}/workflows", tags=["workflows"])


class Revision(Contract):
    expected_revision: int = Field(ge=1)


class DraftCreate(Contract):
    name: GraphName
    graph: Graph = Field(default_factory=Graph)


class DraftEdit(Revision):
    name: GraphName | None = None
    graph: Graph | None = None
    archived: bool | None = None

    @model_validator(mode="after")
    def has_edit(self):
        if self.name is None and self.graph is None and self.archived is None:
            raise ValueError("Include at least one change.")
        return self


class WorkflowSummary(Contract):
    model_config = ConfigDict(from_attributes=True)
    id: str
    workspace_id: str
    name: str
    revision: int
    archived: bool
    updated_at: datetime


class WorkflowView(WorkflowSummary):
    graph: Graph
    validation: ValidationReport


class VersionView(Contract):
    model_config = ConfigDict(from_attributes=True)
    id: str
    workflow_id: str
    revision: int
    name: str
    graph: Graph
    created_at: datetime


def workflow_for(db: Session, workspace_id: str, workflow_id: str, *, lock=False) -> Workflow:
    query = select(Workflow).where(
        Workflow.id == workflow_id, Workflow.workspace_id == workspace_id
    )
    if lock:
        query = query.with_for_update()
    workflow = db.scalar(query)
    if workflow is None:
        raise ApiError(404, "workflow_not_found", "Workflow not found.")
    return workflow


def require_revision(workflow: Workflow, expected: int) -> None:
    if workflow.revision != expected:
        raise ApiError(409, "stale_revision", "This draft changed. Reload before saving again.")


def workspace_binding(
    db: Session, workflow: Workflow, node: Node, operation: Operation, user_id: str | None
):
    trigger_requirements = trigger_binding_issues(db, workflow.workspace_id, node, operation)
    if trigger_requirements is not None:
        return trigger_requirements
    connector_requirements = binding_check(db, workflow.workspace_id, node, operation, user_id)
    if connector_requirements is not None:
        return connector_requirements
    if node.type == "ai_agent":
        try:
            provider_for(Settings())
        except ApiError as error:
            return [Requirement(code=error.code, message=str(error.detail), node_id=node.id)]
    requirements = binding_issues(node, operation)
    if node.type in {"subworkflow", "for_each"}:
        field = "body_workflow_version_id" if node.type == "for_each" else "workflow_version_id"
        version_id = node.config.get(field)
        if isinstance(version_id, str) and compatible_child(db, workflow, version_id):
            return []
    if node.type == "approval":
        reviewers = node.config.get("reviewer_user_ids")
        if (
            isinstance(reviewers, list)
            and reviewers
            and all(isinstance(value, str) for value in reviewers)
        ):
            members = db.scalars(
                select(Membership.user_id).where(
                    Membership.workspace_id == workflow.workspace_id,
                    Membership.user_id.in_(reviewers),
                )
            )
            if set(members) == set(reviewers):
                return []
    return requirements


def compatible_child(db: Session, workflow: Workflow, version_id: str) -> bool:
    pending = [version_id]
    visited = set()
    while pending:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        source = db.execute(
            select(Workflow.id, WorkflowVersion.graph)
            .join(WorkflowVersion)
            .where(
                WorkflowVersion.id == current,
                Workflow.workspace_id == workflow.workspace_id,
                Workflow.archived.is_(False),
            )
        ).one_or_none()
        if source is None or source.id == workflow.id:
            return False
        for item in Graph.model_validate(source.graph).nodes:
            field = {
                "for_each": "body_workflow_version_id",
                "subworkflow": "workflow_version_id",
            }.get(item.type)
            if field and isinstance(child := item.config.get(field), str):
                pending.append(child)
    return True


def validate_workflow(
    db: Session,
    workflow: Workflow,
    user_id: str | None = None,
    *,
    reused_nodes: set[str] | None = None,
) -> ValidationReport:
    graph = Graph.model_validate(workflow.graph)
    if len(graph.nodes) > Settings().max_graph_nodes:
        return ValidationReport(
            ready=False,
            requirements=[
                Requirement(
                    code="graph_limit_exceeded",
                    message="The draft exceeds the workspace graph limit.",
                )
            ],
        )
    report = validate_graph(
        graph,
        lambda node, operation: (
            []
            if reused_nodes and node.id in reused_nodes
            else workspace_binding(db, workflow, node, operation, user_id)
        ),
    )
    handler = graph.settings.error_workflow_id
    if handler and (
        handler == workflow.id or not error_handler_version(db, workflow.workspace_id, handler)
    ):
        return ValidationReport(
            ready=False,
            requirements=[
                *report.requirements,
                Requirement(
                    code="invalid_error_workflow",
                    field="error_workflow_id",
                    message="Choose a different published workflow with a Manual Trigger in this workspace.",
                ),
            ],
        )
    return report


def workflow_view(db: Session, workflow: Workflow, user_id: str) -> WorkflowView:
    return WorkflowView(
        **WorkflowSummary.model_validate(workflow).model_dump(),
        graph=Graph.model_validate(workflow.graph),
        validation=validate_workflow(db, workflow, user_id),
    )


@catalog_router.get("/operations")
def catalog(_: CurrentUser) -> list[OperationView]:
    return [OperationView.from_operation(operation) for operation in OPERATIONS.values()]


@router.get("/error-handlers")
def list_error_handlers(workspace_id: str, principal: CurrentUser, db: Db) -> list[WorkflowSummary]:
    require_role(db, workspace_id, principal.user.id)
    workflows = db.scalars(
        select(Workflow)
        .join(Trigger, Trigger.workflow_id == Workflow.id)
        .where(
            Workflow.workspace_id == workspace_id,
            Workflow.archived.is_(False),
            Trigger.kind == "manual_trigger",
        )
        .order_by(Workflow.name, Workflow.id)
    )
    return [WorkflowSummary.model_validate(workflow) for workflow in workflows]


@router.get("")
def list_workflows(workspace_id: str, principal: CurrentUser, db: Db) -> list[WorkflowSummary]:
    require_role(db, workspace_id, principal.user.id)
    rows = db.scalars(
        select(Workflow)
        .where(Workflow.workspace_id == workspace_id)
        .order_by(
            Workflow.archived,
            desc(Workflow.updated_at),
            Workflow.id,
        )
    )
    return [WorkflowSummary.model_validate(workflow) for workflow in rows]


@router.post("", status_code=201)
def create_workflow(
    workspace_id: str, data: DraftCreate, principal: WriteUser, db: Db
) -> WorkflowView:
    require_role(db, workspace_id, principal.user.id, Role.EDITOR)
    workflow = Workflow(
        workspace_id=workspace_id,
        name=data.name,
        graph=data.graph.model_dump(by_alias=True, mode="json"),
    )
    db.add(workflow)
    db.commit()
    return workflow_view(db, workflow, principal.user.id)


@router.get("/{workflow_id}")
def get_workflow(
    workspace_id: str, workflow_id: str, principal: CurrentUser, db: Db
) -> WorkflowView:
    require_role(db, workspace_id, principal.user.id)
    return workflow_view(db, workflow_for(db, workspace_id, workflow_id), principal.user.id)


@router.patch("/{workflow_id}")
def edit_workflow(
    workspace_id: str,
    workflow_id: str,
    data: DraftEdit,
    principal: WriteUser,
    db: Db,
) -> WorkflowView:
    require_role(db, workspace_id, principal.user.id, Role.EDITOR)
    workflow = workflow_for(db, workspace_id, workflow_id)
    require_revision(workflow, data.expected_revision)
    changes = data.model_dump(
        exclude_none=True, exclude={"expected_revision"}, mode="json", by_alias=True
    )
    statement = (
        update(Workflow)
        .where(Workflow.id == workflow.id, Workflow.revision == data.expected_revision)
        .values(**changes, revision=data.expected_revision + 1, updated_at=func.now())
    )
    if db.execute(statement).rowcount != 1:
        raise ApiError(409, "stale_revision", "This draft changed. Reload before saving again.")
    db.refresh(workflow)
    if data.archived is True:
        trigger = trigger_for(db, workflow.id, lock=True)
        if trigger is not None:
            trigger.enabled = False
    db.commit()
    return workflow_view(db, workflow, principal.user.id)


@router.post("/{workflow_id}/duplicate", status_code=201)
def duplicate_workflow(
    workspace_id: str,
    workflow_id: str,
    principal: WriteUser,
    db: Db,
) -> WorkflowView:
    require_role(db, workspace_id, principal.user.id, Role.EDITOR)
    source = workflow_for(db, workspace_id, workflow_id)
    draft = Workflow(
        workspace_id=workspace_id, name=f"{source.name[:113]} (copy)", graph=source.graph
    )
    db.add(draft)
    db.commit()
    return workflow_view(db, draft, principal.user.id)


@router.post("/{workflow_id}/validate")
def validate_draft(
    workspace_id: str,
    workflow_id: str,
    data: Revision,
    principal: CurrentUser,
    db: Db,
) -> ValidationReport:
    require_role(db, workspace_id, principal.user.id)
    workflow = workflow_for(db, workspace_id, workflow_id)
    require_revision(workflow, data.expected_revision)
    return validate_workflow(db, workflow, principal.user.id)


@router.post("/{workflow_id}/publish", response_model=VersionView)
def publish_workflow(
    workspace_id: str,
    workflow_id: str,
    data: Revision,
    principal: WriteUser,
    db: Db,
) -> VersionView:
    require_role(db, workspace_id, principal.user.id, Role.OWNER)
    workflow = workflow_for(db, workspace_id, workflow_id, lock=True)
    require_revision(workflow, data.expected_revision)
    if workflow.archived:
        raise ApiError(409, "workflow_archived", "Restore the workflow before publishing.")
    report = validate_workflow(db, workflow, principal.user.id)
    if not report.ready:
        raise ApiError(422, "workflow_needs_setup", report.requirements[0].message)
    published = db.scalar(
        select(WorkflowVersion).where(
            WorkflowVersion.workflow_id == workflow.id,
            WorkflowVersion.revision == workflow.revision,
        )
    )
    if published is None:
        published = WorkflowVersion(
            workflow_id=workflow.id,
            name=workflow.name,
            revision=workflow.revision,
            graph={key: value for key, value in workflow.graph.items() if key != "pinned_data"},
        )
        db.add(published)
        db.flush()
        sync_trigger(db, workflow, published, principal.user.id)
        db.commit()
    return VersionView.model_validate(published)


@router.get("/{workflow_id}/versions")
def list_versions(
    workspace_id: str, workflow_id: str, principal: CurrentUser, db: Db
) -> list[VersionView]:
    require_role(db, workspace_id, principal.user.id)
    workflow = workflow_for(db, workspace_id, workflow_id)
    versions = db.scalars(
        select(WorkflowVersion)
        .where(WorkflowVersion.workflow_id == workflow.id)
        .order_by(WorkflowVersion.revision.desc())
    )
    return [VersionView.model_validate(version) for version in versions]
