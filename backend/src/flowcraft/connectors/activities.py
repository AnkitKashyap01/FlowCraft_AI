import logging

import httpx
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from temporalio import activity
from temporalio.exceptions import ApplicationError

from flowcraft.ai.models import AgentToolInvocation
from flowcraft.api.errors import ApiError
from flowcraft.approvals.models import Approval
from flowcraft.approvals.service import guard_write
from flowcraft.artifacts.storage import ArtifactStore
from flowcraft.connectors.http import ProviderError
from flowcraft.connectors.service import (
    OAUTH_KINDS,
    access_token,
    approved_hosts,
    binding_check,
    connection_for,
    credential_material,
    operation_adapter,
    performs_write,
)
from flowcraft.core.config import Settings
from flowcraft.orchestration.models import ActionAttempt, NodeRun, utcnow
from flowcraft.orchestration.preview import preview
from flowcraft.orchestration.store import authorize_run, record_event, run_for
from flowcraft.orchestration.wire import StepOutcome, StepRequest
from flowcraft.workflows.catalog import OPERATIONS
from flowcraft.workflows.mapping import MappingError, resolve_inputs
from flowcraft.workflows.schemas import Graph, Node

log = logging.getLogger(__name__)


def fault(code: str, message: str) -> dict:
    return {"code": code, "message": message, "retryable": False}


class ConnectorActivities:
    def __init__(self, sessions: sessionmaker, settings: Settings, transport=None):
        self.sessions = sessions
        self.settings = settings
        self.transport = transport

    @activity.defn(name="flowcraft.connector")
    def execute(self, request: StepRequest) -> StepOutcome:
        with self.sessions() as db:
            run = run_for(db, request.run_id, lock=True)
            if run.cancel_requested or run.status == "canceled":
                return StepOutcome(None, aborted=True)
            node_run = db.get(NodeRun, (run.id, request.node_id))
            if node_run is None:
                node_run = NodeRun(
                    run_id=run.id,
                    node_id=request.node_id,
                    status="running",
                    started_at=utcnow(),
                    inspection={"parents": request.active_parents},
                )
                db.add(node_run)
                record_event(db, run, "node_started", node_id=node_run.node_id)
            elif node_run.status != "running":
                return StepOutcome(node_run.port, review_required=node_run.status == "needs_review")
            attempt = db.get(ActionAttempt, (run.id, request.node_id))
            if attempt is not None and attempt.status == "started":
                error = fault(
                    "write_needs_review",
                    "The previous write may have been accepted by the provider.",
                )
                return self.finish(db, request, error=error, review=True)

            invocation = db.get(AgentToolInvocation, (run.id, request.node_id))
            node = (
                Node.model_validate(invocation.node)
                if invocation
                else next(
                    item
                    for item in Graph.model_validate(run.snapshot).nodes
                    if item.id == request.node_id
                )
            )
            spec = OPERATIONS[(node.type, node.version, node.operation)]
            writes = True
            try:
                authorize_run(db, run)
                if invocation and invocation.approval_id:
                    decision = db.get_one(Approval, invocation.approval_id)
                    if (
                        decision.run_id != run.id
                        or decision.status != "approved"
                        or decision.review != node.config
                    ):
                        raise ApiError(
                            409,
                            "ai_tool_not_approved",
                            "The tool action does not match an approved proposal.",
                        )
                issues = binding_check(db, run.workspace_id, node, spec, run.user_id)
                if issues:
                    issue = issues[0]
                    return self.finish(db, request, error=fault(issue.code, issue.message))
                rows = db.scalars(
                    select(NodeRun).where(
                        NodeRun.run_id == run.id,
                        NodeRun.port.is_not(None),
                    )
                ).all()
                results = {
                    row.node_id: row.error if row.port == "error" else row.data for row in rows
                }
                inbound = {key: results[key] for key in request.active_parents}
                incoming = next(iter(inbound.values())) if len(inbound) == 1 else inbound
                config = spec.config.model_validate(
                    resolve_inputs(node.config, incoming, results)
                ).model_dump(mode="json")
                node_run.inspection = {"parents": request.active_parents, "input": preview(config)}
                writes = performs_write(spec, config)
                if writes:
                    guard_write(db, run, node.id, config)
                kind = spec.credential
                connection = (
                    None
                    if kind == "http" and config["auth"] == "none"
                    else connection_for(
                        db,
                        run.workspace_id,
                        node.connection_id,
                        lock=True,
                    )
                )
                material = credential_material(self.settings, connection)
                hosts = approved_hosts(db, run.workspace_id) if kind == "http" else None
            except (ValidationError, MappingError):
                return self.finish(
                    db,
                    request,
                    error=fault(
                        "invalid_node_inputs", "Resolve the node's required input mappings."
                    ),
                )
            except ApiError as error:
                return self.finish(db, request, error=fault(error.code, str(error.detail)))

            if writes:
                db.add(ActionAttempt(run_id=run.id, node_id=request.node_id, status="started"))
            db.commit()
            artifacts = ArtifactStore(db, self.settings.artifact_directory, run.workspace_id)
            try:
                with httpx.Client(timeout=12, trust_env=False, transport=self.transport) as client:
                    adapter = operation_adapter(kind, client, material, writes=writes, hosts=hosts)
                    try:
                        result = adapter.execute(node.type, spec.name, config, artifacts)
                    except ProviderError as error:
                        if error.code != "connection_expired" or kind not in OAUTH_KINDS:
                            raise
                        connection = connection_for(
                            db, run.workspace_id, node.connection_id, lock=True
                        )
                        db.refresh(connection)
                        token = access_token(self.settings, connection, force_refresh=True)
                        db.commit()
                        result = operation_adapter(
                            kind, client, {"access_token": token}, writes=writes
                        ).execute(
                            node.type,
                            spec.name,
                            config,
                            artifacts,
                        )
                output = spec.output.model_validate(result).model_dump(mode="json")
            except ProviderError as error:
                if error.code == "provider_throttled":
                    locked = run_for(db, request.run_id, lock=True)
                    record_event(
                        db, locked, "provider_throttled", node_id=request.node_id, provider=kind
                    )
                    db.commit()
                    log.warning(
                        "Provider throttled the request",
                        extra={
                            "workflow_id": run.workflow_id,
                            "run_id": run.id,
                            "node_id": request.node_id,
                            "provider": kind,
                            "operation": spec.name,
                        },
                    )
                if (
                    error.retryable
                    and not writes
                    and activity.in_activity()
                    and activity.info().attempt < (3 if kind == "http" else spec.retry_attempts)
                ):
                    raise ApplicationError(error.message, type=error.code) from None
                return self.finish(db, request, error=error.payload(), review=error.uncertain)
            except ApiError as error:
                return self.finish(db, request, error=fault(error.code, str(error.detail)))
            except (KeyError, ValueError, TypeError, ValidationError):
                return self.finish(
                    db,
                    request,
                    error=fault(
                        "malformed_provider_result", "The provider response could not be read."
                    ),
                    review=writes,
                )
            return self.finish(db, request, output=output)

    @staticmethod
    def finish(db, request: StepRequest, *, output=None, error=None, review=False) -> StepOutcome:
        run = run_for(db, request.run_id, lock=True)
        node = db.get_one(NodeRun, (run.id, request.node_id))
        if node.status != "running":
            return StepOutcome(node.port, review_required=node.status == "needs_review")
        node.status = "needs_review" if review else "failed" if error else "succeeded"
        node.port = None if review else "error" if error else "main"
        node.data = None if run.data_purged_at else output
        node.error = error
        node.finished_at = utcnow()
        attempt = db.get(ActionAttempt, (run.id, request.node_id))
        if attempt is not None:
            attempt.status = node.status
            attempt.finished_at = node.finished_at
        record_event(
            db, run, "node_" + node.status, node_id=node.node_id, port=node.port, error=error
        )
        db.commit()
        return StepOutcome(node.port, review_required=review)
