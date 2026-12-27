from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from croniter import croniter
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from flowcraft.api.errors import ApiError
from flowcraft.connectors.models import Connection
from flowcraft.orchestration.models import NodeRun, OutboxEvent, Run, RunEvent, Trigger, utcnow
from flowcraft.workflows.models import Workflow, WorkflowVersion
from flowcraft.workflows.operation import Operation
from flowcraft.workflows.schemas import Graph, Node, Requirement
from flowcraft.workspaces.access import Role, require_role

TERMINAL = frozenset({"succeeded", "failed", "canceled", "skipped", "needs_review"})
IN_PROGRESS = frozenset({"queued", "running"})


def utc_timestamp(stamp: datetime) -> datetime:
    return stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else stamp.astimezone(UTC)


def run_for(db: Session, run_id: str, *, workspace_id: str | None = None, lock=False) -> Run:
    query = select(Run).where(Run.id == run_id)
    if workspace_id:
        query = query.where(Run.workspace_id == workspace_id)
    if lock:
        if db.get_bind().dialect.name == "sqlite":
            # SQLite ignores SELECT FOR UPDATE. Acquire its write lock before reading the event counter.
            acquire = update(Run).where(Run.id == run_id)
            if workspace_id:
                acquire = acquire.where(Run.workspace_id == workspace_id)
            db.execute(
                acquire.values(last_event=Run.last_event).execution_options(
                    synchronize_session=False
                )
            )
        query = query.with_for_update().execution_options(populate_existing=True)
    run = db.scalar(query)
    if run is None:
        raise ApiError(404, "run_not_found", "Workflow run not found.")
    return run


def record_event(db: Session, run: Run, kind: str, *, node_id: str | None = None, **detail) -> None:
    run.last_event += 1
    db.add(
        RunEvent(run_id=run.id, sequence=run.last_event, kind=kind, node_id=node_id, detail=detail)
    )


def append_outbox(db: Session, run: Run, kind: str, *, event_key: str = "") -> None:
    db.add(OutboxEvent(run_id=run.id, kind=kind, event_key=event_key))


def trigger_node(graph: dict) -> Node:
    parsed = Graph.model_validate(graph)
    for node in parsed.nodes:
        if node.type in {"manual_trigger", "schedule_trigger", "webhook_trigger"}:
            if node.type == "schedule_trigger" and parsed.settings.timezone:
                node.config["timezone"] = parsed.settings.timezone
            return node
    raise ApiError(422, "trigger_required", "Add a supported trigger to the workflow.")


def next_schedule(config: dict, after: datetime) -> datetime:
    zone = ZoneInfo(config["timezone"])
    result = croniter(config["cron"], utc_timestamp(after).astimezone(zone)).get_next(datetime)
    return result.astimezone(UTC)


def trigger_for(db: Session, workflow_id: str, *, lock=False) -> Trigger | None:
    query = select(Trigger).where(Trigger.workflow_id == workflow_id)
    if lock:
        query = query.with_for_update()
    return db.scalar(query)


def sync_trigger(
    db: Session,
    workflow: Workflow,
    published: WorkflowVersion,
    publisher_user_id: str,
) -> None:
    node = trigger_node(published.graph)
    current = trigger_for(db, workflow.id, lock=True)
    config = node.config
    same_schedule = (
        current is not None
        and current.kind == node.type == "schedule_trigger"
        and current.config.get("cron") == config["cron"]
        and current.config.get("timezone") == config["timezone"]
    )
    if current is None:
        current = Trigger(workflow_id=workflow.id)
        db.add(current)
    if not same_schedule:
        current.next_at = (
            next_schedule(config, utcnow()) if node.type == "schedule_trigger" else None
        )
    current.version_id = published.id
    current.publisher_user_id = publisher_user_id
    current.kind = node.type
    current.node_id = node.id
    current.config = config
    current.enabled = True


def webhook_credential(db: Session, workspace_id: str, connection_id: str) -> Connection | None:
    return db.scalar(
        select(Connection).where(
            Connection.id == connection_id,
            Connection.workspace_id == workspace_id,
            Connection.kind == "webhook_signing",
            Connection.disconnected_at.is_(None),
        )
    )


def trigger_binding_issues(
    db: Session,
    workspace_id: str,
    node: Node,
    operation: Operation,
) -> list[Requirement] | None:
    if operation.category != "trigger":
        return None
    if node.type == "webhook_trigger":
        key = node.config.get("signing_connection_id")
        if not isinstance(key, str) or webhook_credential(db, workspace_id, key) is None:
            return [
                Requirement(
                    code="signing_connection_unavailable",
                    node_id=node.id,
                    field="signing_connection_id",
                    message="Select a signing credential created in this workspace.",
                )
            ]
    return []


def enqueue_run(
    db: Session,
    workflow: Workflow,
    user_id: str,
    *,
    mode: str,
    graph: dict,
    revision: int,
    input_data,
    version: WorkflowVersion | None = None,
    trigger: Trigger | None = None,
    dedup_key: str | None = None,
    skipped=False,
    parent_run_id: str | None = None,
    dispatch: bool = True,
    target_node_id: str | None = None,
    retry_of_run_id: str | None = None,
    replay_of_run_id: str | None = None,
) -> Run:
    node = trigger_node(graph)
    run = Run(
        workspace_id=workflow.workspace_id,
        workflow_id=workflow.id,
        user_id=user_id,
        parent_run_id=parent_run_id,
        version_id=version.id if version is not None else None,
        trigger_id=trigger.id if trigger is not None else None,
        revision=revision,
        mode=mode,
        snapshot=graph,
        input_data=input_data,
        trigger_kind=node.type,
        trigger_node_id=node.id,
        target_node_id=target_node_id,
        retry_of_run_id=retry_of_run_id,
        replay_of_run_id=replay_of_run_id,
        dedup_key=dedup_key,
        status="skipped" if skipped else "queued",
        finished_at=utcnow() if skipped else None,
    )
    db.add(run)
    db.flush()
    if skipped:
        record_event(db, run, "run_skipped", reason="schedule_overlap")
        apply_execution_data_policy(db, run)
    else:
        record_event(db, run, "run_queued", mode=mode)
        if dispatch:
            append_outbox(db, run, "run_start")
    return run


def authorize_run(db: Session, run: Run) -> None:
    root = run
    while root.parent_run_id:
        root = db.get_one(Run, root.parent_run_id)
    minimum = Role.OWNER if root.mode in {"schedule", "webhook"} else Role.EDITOR
    require_role(db, run.workspace_id, run.user_id, minimum)


def error_handler_version(db: Session, workspace_id: str, workflow_id: str):
    return db.execute(
        select(Workflow, WorkflowVersion)
        .join(Trigger, Trigger.workflow_id == Workflow.id)
        .join(WorkflowVersion, WorkflowVersion.id == Trigger.version_id)
        .where(
            Workflow.id == workflow_id,
            Workflow.workspace_id == workspace_id,
            Workflow.archived.is_(False),
            Trigger.kind == "manual_trigger",
        )
    ).one_or_none()


def purge_execution_data(db: Session, root: Run) -> None:
    pending = [root]
    now = utcnow()
    while pending:
        run = pending.pop()
        run.data_purged_at = now
        run.input_data = None
        for node in db.scalars(select(NodeRun).where(NodeRun.run_id == run.id)):
            node.data = None
            if node.inspection:
                node.inspection = {
                    key: value
                    for key, value in node.inspection.items()
                    if key in {"parents", "reused"}
                }
            if node.state and run.status in TERMINAL:
                node.state = {key: value for key, value in node.state.items() if key == "routes"}
        pending.extend(db.scalars(select(Run).where(Run.parent_run_id == run.id)))


def apply_execution_data_policy(db: Session, run: Run) -> None:
    if run.parent_run_id:
        if db.get_one(Run, run.parent_run_id).data_purged_at:
            purge_execution_data(db, run)
        return
    policy = Graph.model_validate(run.snapshot).settings.execution_data
    if policy == "none" or (
        policy == "failed_only" and run.status not in {"failed", "needs_review"}
    ):
        purge_execution_data(db, run)


def dispatch_due_schedules(db: Session, *, now: datetime | None = None) -> list[str]:
    cutoff = now or utcnow()
    due = db.scalars(
        select(Trigger)
        .where(
            Trigger.kind == "schedule_trigger", Trigger.enabled.is_(True), Trigger.next_at <= cutoff
        )
        .order_by(Trigger.next_at, Trigger.id)
        .limit(30)
        .with_for_update(skip_locked=True)
    ).all()
    dispatched = []
    for trigger in due:
        workflow = db.get_one(Workflow, trigger.workflow_id)
        version = db.get_one(WorkflowVersion, trigger.version_id)
        if workflow.archived:
            trigger.enabled = False
            continue
        try:
            require_role(db, workflow.workspace_id, trigger.publisher_user_id, Role.OWNER)
        except ApiError:
            trigger.enabled = False
            continue
        occurrence = utc_timestamp(trigger.next_at)
        active_run = db.scalar(
            select(Run.id)
            .where(
                Run.trigger_id == trigger.id,
                Run.mode == "schedule",
                Run.status.in_(IN_PROGRESS),
            )
            .limit(1)
        )
        dedup_key = occurrence.isoformat()
        existing = db.scalar(
            select(Run.id).where(Run.trigger_id == trigger.id, Run.dedup_key == dedup_key)
        )
        if existing is None:
            run = enqueue_run(
                db,
                workflow,
                trigger.publisher_user_id,
                mode="schedule",
                graph=version.graph,
                revision=version.revision,
                version=version,
                input_data={"scheduled_at": dedup_key, "timezone": trigger.config["timezone"]},
                trigger=trigger,
                dedup_key=dedup_key,
                skipped=active_run is not None,
            )
            dispatched.append(run.id)
        trigger.next_at = next_schedule(trigger.config, occurrence)
    db.commit()
    return dispatched
