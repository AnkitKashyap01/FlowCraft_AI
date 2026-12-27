from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import ConfigDict, Field, JsonValue
from sqlalchemy import select, tuple_

from flowcraft.api.dependencies import CurrentUser, Db, WriteUser
from flowcraft.api.errors import ApiError
from flowcraft.api.workflows import require_revision, validate_workflow, workflow_for
from flowcraft.orchestration.models import NodeRun, Run, RunEvent, utcnow
from flowcraft.orchestration.preview import preview
from flowcraft.orchestration.store import (
    TERMINAL,
    append_outbox,
    enqueue_run,
    next_schedule,
    record_event,
    run_for,
    trigger_for,
    trigger_node,
)
from flowcraft.workflows.models import WorkflowVersion
from flowcraft.workflows.schemas import Contract
from flowcraft.workspaces.access import Role, require_role

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["runs"])
Limit = Annotated[int, Query(ge=1, le=100)]


class StartRun(Contract):
    mode: Literal["draft", "published"] = "draft"
    expected_revision: int = Field(ge=1)
    input: JsonValue = None


class TriggerView(Contract):
    model_config = ConfigDict(from_attributes=True)
    id: str
    kind: str
    enabled: bool
    next_at: datetime | None
    version_id: str


class TriggerUpdate(Contract):
    enabled: bool


class RunView(Contract):
    model_config = ConfigDict(from_attributes=True)
    id: str
    workflow_id: str
    version_id: str | None
    revision: int
    mode: str
    status: str
    trigger_kind: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested: bool
    error: dict | None


class RunPage(Contract):
    items: list[RunView]
    next_cursor: str | None


class NodeRunView(Contract):
    node_id: str
    status: str
    port: str | None
    data: JsonValue
    error: dict | None
    started_at: datetime | None
    finished_at: datetime | None


class RunDetail(RunView):
    nodes: list[NodeRunView]


class EventView(Contract):
    model_config = ConfigDict(from_attributes=True)
    sequence: int
    kind: str
    node_id: str | None
    detail: dict
    created_at: datetime


class EventPage(Contract):
    items: list[EventView]
    next_cursor: int | None


@router.get("/workflows/{workflow_id}/trigger")
def get_trigger(
    workspace_id: str, workflow_id: str, principal: CurrentUser, db: Db
) -> TriggerView | None:
    require_role(db, workspace_id, principal.user.id)
    workflow_for(db, workspace_id, workflow_id)
    trigger = trigger_for(db, workflow_id)
    return TriggerView.model_validate(trigger) if trigger is not None else None


@router.put("/workflows/{workflow_id}/trigger")
def update_trigger(
    workspace_id: str,
    workflow_id: str,
    data: TriggerUpdate,
    principal: WriteUser,
    db: Db,
) -> TriggerView:
    require_role(db, workspace_id, principal.user.id, Role.OWNER)
    workflow = workflow_for(db, workspace_id, workflow_id, lock=True)
    trigger = trigger_for(db, workflow.id, lock=True)
    if trigger is None or trigger.kind == "manual_trigger":
        raise ApiError(404, "trigger_not_found", "Publish a scheduled or webhook trigger first.")
    if workflow.archived and data.enabled:
        raise ApiError(
            409, "workflow_archived", "Restore the workflow before enabling its trigger."
        )
    if data.enabled and not trigger.enabled and trigger.kind == "schedule_trigger":
        trigger.next_at = next_schedule(trigger.config, utcnow())
    trigger.enabled = data.enabled
    if data.enabled:
        trigger.publisher_user_id = principal.user.id
    db.commit()
    return TriggerView.model_validate(trigger)


@router.post("/workflows/{workflow_id}/runs", status_code=202)
def start_run(
    workspace_id: str,
    workflow_id: str,
    data: StartRun,
    principal: WriteUser,
    db: Db,
) -> RunView:
    require_role(db, workspace_id, principal.user.id, Role.EDITOR)
    workflow = workflow_for(db, workspace_id, workflow_id, lock=True)
    if workflow.archived:
        raise ApiError(409, "workflow_archived", "Restore the workflow before running it.")
    version = None
    trigger = None
    graph = workflow.graph
    revision = workflow.revision
    if data.mode == "draft":
        require_revision(workflow, data.expected_revision)
        report = validate_workflow(db, workflow, principal.user.id)
        if not report.ready:
            raise ApiError(422, "workflow_needs_setup", report.requirements[0].message)
    else:
        trigger = trigger_for(db, workflow.id)
        if trigger is None:
            raise ApiError(
                409, "published_version_required", "Publish the workflow before running it."
            )
        version = db.get_one(WorkflowVersion, trigger.version_id)
        if version.revision != data.expected_revision:
            raise ApiError(409, "stale_version", "Reload before running the published version.")
        graph, revision = version.graph, version.revision
    node = trigger_node(graph)
    if node.type == "schedule_trigger":
        input_data = {"scheduled_at": utcnow().isoformat(), "timezone": node.config["timezone"]}
    elif node.type == "webhook_trigger":
        input_data = {"body": data.input, "query": {}, "delivery_id": "manual-test"}
    else:
        input_data = data.input
    run = enqueue_run(
        db,
        workflow,
        principal.user.id,
        mode=data.mode,
        graph=graph,
        revision=revision,
        input_data=input_data,
        version=version,
        trigger=trigger,
    )
    db.commit()
    return RunView.model_validate(run)


@router.get("/runs")
def list_runs(
    workspace_id: str,
    principal: CurrentUser,
    db: Db,
    limit: Limit = 25,
    cursor: str | None = None,
    workflow_id: str | None = None,
) -> RunPage:
    require_role(db, workspace_id, principal.user.id)
    query = select(Run).where(Run.workspace_id == workspace_id)
    if workflow_id is not None:
        workflow_for(db, workspace_id, workflow_id)
        query = query.where(Run.workflow_id == workflow_id)
    if cursor:
        boundary = run_for(db, cursor, workspace_id=workspace_id)
        if workflow_id and boundary.workflow_id != workflow_id:
            raise ApiError(422, "invalid_cursor", "The cursor belongs to a different workflow.")
        query = query.where(tuple_(Run.created_at, Run.id) < (boundary.created_at, boundary.id))
    rows = db.scalars(query.order_by(Run.created_at.desc(), Run.id.desc()).limit(limit + 1)).all()
    return RunPage(
        items=[RunView.model_validate(run) for run in rows[:limit]],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.get("/runs/{run_id}")
def inspect_run(workspace_id: str, run_id: str, principal: CurrentUser, db: Db) -> RunDetail:
    require_role(db, workspace_id, principal.user.id)
    run = run_for(db, run_id, workspace_id=workspace_id)
    nodes = db.scalars(
        select(NodeRun)
        .where(NodeRun.run_id == run.id)
        .order_by(NodeRun.started_at, NodeRun.node_id)
    )
    return RunDetail(
        **RunView.model_validate(run).model_dump(),
        nodes=[
            NodeRunView(
                node_id=node.node_id,
                status=node.status,
                port=node.port,
                data=preview(node.data),
                error=node.error,
                started_at=node.started_at,
                finished_at=node.finished_at,
            )
            for node in nodes
        ],
    )


@router.get("/runs/{run_id}/events")
def list_events(
    workspace_id: str,
    run_id: str,
    principal: CurrentUser,
    db: Db,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Limit = 50,
) -> EventPage:
    require_role(db, workspace_id, principal.user.id)
    run_for(db, run_id, workspace_id=workspace_id)
    rows = db.scalars(
        select(RunEvent)
        .where(RunEvent.run_id == run_id, RunEvent.sequence > after)
        .order_by(RunEvent.sequence)
        .limit(limit),
    ).all()
    return EventPage(
        items=[EventView.model_validate(event) for event in rows],
        next_cursor=rows[-1].sequence if rows else None,
    )


@router.post("/runs/{run_id}/cancel", status_code=202)
def cancel_run(workspace_id: str, run_id: str, principal: WriteUser, db: Db) -> RunView:
    require_role(db, workspace_id, principal.user.id, Role.EDITOR)
    run = run_for(db, run_id, workspace_id=workspace_id, lock=True)
    if run.status not in TERMINAL and not run.cancel_requested:
        run.cancel_requested = True
        record_event(db, run, "run_cancel_requested")
        if run.status == "queued":
            run.status = "canceled"
            run.finished_at = utcnow()
            record_event(db, run, "run_canceled")
        else:
            append_outbox(db, run, "run_cancel")
        db.commit()
    return RunView.model_validate(run)
