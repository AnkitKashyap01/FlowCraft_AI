import logging

from sqlalchemy.orm import sessionmaker
from temporalio import activity

from flowcraft.api.errors import ApiError
from flowcraft.connectors.service import OAUTH_KINDS
from flowcraft.core.config import Settings
from flowcraft.orchestration.models import NodeRun, utcnow
from flowcraft.orchestration.store import TERMINAL, authorize_run, record_event, run_for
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
                return Plan([])
            try:
                authorize_run(db, run)
            except ApiError:
                run.status = "failed"
                run.error = problem("workspace_access_revoked")
                run.finished_at = utcnow()
                record_event(db, run, "run_failed", error=run.error)
                return Plan([])
            if run.status != "running":
                run.status = "running"
                run.started_at = utcnow()
                record_event(db, run, "run_started")
            graph = Graph.model_validate(run.snapshot)
            steps = []
            for node in graph.nodes:
                operation = OPERATIONS[(node.type, node.version, node.operation)]
                connector = operation.credential in OAUTH_KINDS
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
                        attempts=max(2, operation.retry_attempts)
                        if connector
                        else operation.retry_attempts,
                        handler="flowcraft.connector" if connector else "flowcraft.step",
                        queue=self.settings.temporal_connector_queue if connector else None,
                    )
                )
            return Plan(steps)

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
                run_id=run.id, node_id=request.node_id, status="running", started_at=utcnow()
            )
            db.add(node)
            record_event(db, run, "node_started", node_id=node.node_id)
            try:
                authorize_run(db, run)
            except ApiError:
                node.error = problem("workspace_access_revoked")
            if node.error is None:
                if request.node_id != run.trigger_node_id:
                    node.error = problem("node_unavailable")
                else:
                    node.data = (
                        {"payload": run.input_data, "run_id": run.id}
                        if run.trigger_kind == "manual_trigger"
                        else run.input_data
                    )
            node.finished_at = utcnow()
            node.status = "failed" if node.error else "succeeded"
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
            record_event(db, run, "run_" + run.status, error=run.error)
