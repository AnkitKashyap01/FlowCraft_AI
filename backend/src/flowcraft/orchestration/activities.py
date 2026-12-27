import logging

from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker
from temporalio import activity

from flowcraft.api.errors import ApiError
from flowcraft.approvals.models import Approval
from flowcraft.connectors.service import CONNECTOR_KINDS
from flowcraft.core.config import Settings
from flowcraft.orchestration.control_logic import CONTROL_TYPES, graph_paths, reachable, test_pins
from flowcraft.orchestration.models import NodeRun, Run, utcnow
from flowcraft.orchestration.preview import preview
from flowcraft.orchestration.store import (
    TERMINAL,
    apply_execution_data_policy,
    authorize_run,
    enqueue_run,
    error_handler_version,
    record_event,
    run_for,
    utc_timestamp,
)
from flowcraft.orchestration.wire import FinishRequest, Plan, PlannedStep, StepOutcome, StepRequest
from flowcraft.workflows.catalog import OPERATIONS
from flowcraft.workflows.schemas import Graph

log = logging.getLogger(__name__)

FAILURES = {
    "execution_unavailable": "A runtime step could not be completed.",
    "invalid_execution_plan": "The saved graph cannot be executed.",
    "node_failed": "A node failed without an error route.",
    "node_unavailable": "This node has no runtime handler.",
    "workspace_access_revoked": "The initiating user no longer has access to run this workflow.",
    "workflow_timed_out": "This workflow reached its configured time limit.",
}


def problem(code: str) -> dict:
    return {"code": code, "message": FAILURES[code], "retryable": False}


class RunActivities:
    def __init__(self, sessions: sessionmaker, settings: Settings | None = None):
        self.sessions = sessions
        self.settings = settings or Settings()

    @activity.defn(name="flowcraft.plan")
    def plan(self, run_id: str) -> Plan:
        with self.sessions.begin() as db:
            run = run_for(db, run_id, lock=True)
            if run.status in TERMINAL:
                return Plan([])
            if run.cancel_requested:
                run.status = "canceled"
                run.finished_at = utcnow()
                record_event(db, run, "run_canceled")
                apply_execution_data_policy(db, run)
                return Plan([])
            try:
                authorize_run(db, run)
            except ApiError:
                run.status = "failed"
                run.error = problem("workspace_access_revoked")
                run.finished_at = utcnow()
                record_event(db, run, "run_failed", error=run.error)
                apply_execution_data_policy(db, run)
                return Plan([])
            if run.status != "running":
                run.status = "running"
                run.started_at = utcnow()
                delay = max(
                    0,
                    round((run.started_at - utc_timestamp(run.created_at)).total_seconds() * 1000),
                )
                record_event(db, run, "run_started", queue_delay_ms=delay)
                log.info(
                    "Workflow run started",
                    extra={
                        "workspace_id": run.workspace_id,
                        "workflow_id": run.workflow_id,
                        "run_id": run.id,
                        "queue_delay_ms": delay,
                    },
                )
            graph = Graph.model_validate(run.snapshot)
            steps = []
            successors, predecessors = graph_paths(graph)
            included = reachable(run.target_node_id, predecessors) if run.target_node_id else None
            pins = test_pins(graph, run.mode)
            branch_members = set()
            for split in graph.nodes:
                if split.type == "parallel_split" and isinstance(
                    join := split.config.get("join_node_id"), str
                ):
                    ancestors = reachable(join, predecessors)
                    for target in successors.get(split.id, ()):
                        branch_members.update(reachable(target, successors, stop=join) & ancestors)
            for node in graph.nodes:
                if included is not None and node.id not in included:
                    continue
                operation = OPERATIONS[(node.type, node.version, node.operation)]
                connector = (
                    not node.disabled
                    and node.id not in pins
                    and operation.credential in CONNECTOR_KINDS
                )
                handler = "flowcraft.step"
                if connector:
                    handler = "flowcraft.connector"
                elif not node.disabled and node.type in CONTROL_TYPES and node.id not in pins:
                    handler = "flowcraft.control"
                elif not node.disabled and node.type == "ai_agent" and node.id not in pins:
                    handler = "flowcraft.agent"
                steps.append(
                    PlannedStep(
                        node_id=node.id,
                        node_type=node.type,
                        incoming=[
                            (edge.source, edge.port)
                            for edge in graph.edges
                            if edge.target == node.id
                        ],
                        timeout_seconds=operation.timeout_seconds,
                        attempts=max(
                            2, operation.retry_attempts, 3 if node.type == "http_request" else 1
                        )
                        if connector
                        else operation.retry_attempts,
                        handler=handler,
                        join_split=node.config.get("split_node_id")
                        if node.type == "join"
                        else None,
                        branch_member=node.id in branch_members,
                        queue=self.settings.temporal_connector_queue
                        if connector
                        else self.settings.temporal_ai_queue
                        if handler == "flowcraft.agent"
                        else None,
                    )
                )
            reused = {
                row.node_id: (row.port, (row.state or {}).get("routes", []))
                for row in db.scalars(select(NodeRun).where(NodeRun.run_id == run.id))
                if run.retry_of_run_id and row.port and (row.inspection or {}).get("reused")
            }
            return Plan(
                steps, self.settings.max_concurrent_branches, reused, graph.settings.timeout_seconds
            )

    @activity.defn(name="flowcraft.step")
    def step(self, request: StepRequest) -> StepOutcome:
        with self.sessions.begin() as db:
            run = run_for(db, request.run_id, lock=True)
            if run.cancel_requested or run.status == "canceled":
                return StepOutcome(None, aborted=True)
            node = db.get(NodeRun, (run.id, request.node_id))
            if node is not None:
                return StepOutcome(node.port)
            node = NodeRun(
                run_id=run.id,
                node_id=request.node_id,
                status="running",
                started_at=utcnow(),
                inspection={"parents": request.active_parents},
            )
            db.add(node)
            record_event(db, run, "node_started", node_id=node.node_id)
            try:
                authorize_run(db, run)
            except ApiError:
                node.error = problem("workspace_access_revoked")
            disabled = False
            if node.error is None:
                snapshot = Graph.model_validate(run.snapshot)
                pins = test_pins(snapshot, run.mode)
                definition = next(
                    (item for item in snapshot.nodes if item.id == request.node_id), None
                )
                disabled = bool(definition and definition.disabled)
                if disabled:
                    parent = db.get_one(NodeRun, (run.id, request.active_parents[0]))
                    node.data = parent.error if parent.port == "error" else parent.data
                    node.inspection = {
                        "parents": request.active_parents,
                        "input": preview(node.data),
                    }
                elif request.node_id in pins:
                    node.data = pins[request.node_id]
                    record_event(db, run, "node_used_pinned_data", node_id=node.node_id)
                elif request.node_id != run.trigger_node_id:
                    node.error = problem("node_unavailable")
                else:
                    node.inspection = {"parents": [], "input": preview(run.input_data)}
                    node.data = (
                        {"payload": run.input_data, "run_id": run.id}
                        if run.trigger_kind == "manual_trigger"
                        else run.input_data
                    )
            node.finished_at = utcnow()
            node.status = "failed" if node.error else "disabled" if disabled else "succeeded"
            node.port = "error" if node.error else "main"
            record_event(
                db,
                run,
                "node_" + node.status,
                node_id=node.node_id,
                port=node.port,
                error=node.error,
            )
            log.info(
                "Workflow node settled",
                extra={
                    "workflow_id": run.workflow_id,
                    "run_id": run.id,
                    "node_id": node.node_id,
                    "node_status": node.status,
                },
            )
            return StepOutcome(node.port)

    @activity.defn(name="flowcraft.skip")
    def skip(self, request: StepRequest) -> None:
        with self.sessions.begin() as db:
            run = run_for(db, request.run_id, lock=True)
            if db.get(NodeRun, (run.id, request.node_id)) is None:
                db.add(
                    NodeRun(
                        run_id=run.id,
                        node_id=request.node_id,
                        status="skipped",
                        finished_at=utcnow(),
                    )
                )
                record_event(db, run, "node_skipped", node_id=request.node_id)

    @activity.defn(name="flowcraft.finish")
    def finish(self, request: FinishRequest) -> None:
        with self.sessions.begin() as db:
            run = run_for(db, request.run_id, lock=True)
            if run.status in TERMINAL:
                return
            run.status = (
                "canceled"
                if run.cancel_requested and request.status != "needs_review"
                else request.status
            )
            run.error = problem(request.code) if request.code and run.status == "failed" else None
            run.finished_at = utcnow()
            if run.status in {"canceled", "failed", "needs_review"}:
                children = db.scalars(
                    select(Run)
                    .where(
                        Run.parent_run_id == run.id,
                        Run.status.in_(("queued", "running")),
                    )
                    .with_for_update()
                )
                for child in children:
                    child.cancel_requested = True
                    if child.status == "queued":
                        child.status = "canceled"
                        child.finished_at = run.finished_at
                        record_event(db, child, "run_canceled", reason="parent_finished")
                db.execute(
                    update(Approval)
                    .where(Approval.run_id == run.id, Approval.status == "pending")
                    .values(status="canceled", decided_at=run.finished_at)
                )
            record_event(db, run, "run_" + run.status, error=run.error)
            settings = Graph.model_validate(run.snapshot).settings
            if (
                run.status == "failed"
                and run.mode in {"schedule", "webhook", "published"}
                and settings.error_workflow_id
            ):
                handler = error_handler_version(db, run.workspace_id, settings.error_workflow_id)
                if handler and handler[0].id != run.workflow_id:
                    workflow, version = handler
                    notification = enqueue_run(
                        db,
                        workflow,
                        run.user_id,
                        mode="error_handler",
                        version=version,
                        graph=version.graph,
                        revision=version.revision,
                        input_data={
                            "run_id": run.id,
                            "workflow_id": run.workflow_id,
                            "error": preview(run.error),
                        },
                    )
                    record_event(
                        db,
                        run,
                        "error_workflow_queued",
                        workflow_id=workflow.id,
                        run_id=notification.id,
                    )
                else:
                    record_event(db, run, "error_workflow_unavailable")
            apply_execution_data_policy(db, run)
            log.info(
                "Workflow run settled",
                extra={
                    "workspace_id": run.workspace_id,
                    "workflow_id": run.workflow_id,
                    "run_id": run.id,
                    "node_status": run.status,
                    "error_code": request.code,
                },
            )
