from datetime import datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from temporalio import activity

from flowcraft.api.errors import ApiError
from flowcraft.approvals.service import approval_for, expire_approval, new_approval
from flowcraft.core.config import Settings
from flowcraft.orchestration.control_logic import (
    code_transform,
    current_input,
    evaluate_condition,
    graph_paths,
    reachable,
)
from flowcraft.orchestration.models import NodeRun, Run, utcnow
from flowcraft.orchestration.preview import preview
from flowcraft.orchestration.store import (
    authorize_run,
    enqueue_run,
    record_event,
    run_for,
    utc_timestamp,
)
from flowcraft.orchestration.wire import StepOutcome, StepRequest
from flowcraft.workflows.catalog import OPERATIONS
from flowcraft.workflows.mapping import MappingError, resolve_inputs
from flowcraft.workflows.models import Workflow, WorkflowVersion
from flowcraft.workflows.schemas import Graph


class ControlActivities:
    def __init__(self, sessions: sessionmaker, settings: Settings):
        self.sessions = sessions
        self.settings = settings

    @activity.defn(name="flowcraft.control")
    def execute(self, request: StepRequest) -> StepOutcome:
        with self.sessions.begin() as db:
            run = run_for(db, request.run_id, lock=True)
            if run.cancel_requested:
                return StepOutcome(None, aborted=True)
            node_run = db.get(NodeRun, (run.id, request.node_id))
            graph = Graph.model_validate(run.snapshot)
            node = next(item for item in graph.nodes if item.id == request.node_id)
            if node_run is not None:
                return self.state(db, run, node_run, node.type)
            node_run = NodeRun(
                run_id=run.id,
                node_id=node.id,
                status="running",
                started_at=utcnow(),
                inspection={"parents": request.active_parents},
            )
            db.add(node_run)
            record_event(db, run, "node_started", node_id=node.id)
            rows = self.results(db, run.id)
            outputs = {
                row.node_id: (row.error if row.port == "error" else row.data)
                for row in rows.values()
                if row.port is not None
            }
            incoming = current_input(request.active_parents, outputs)
            try:
                authorize_run(db, run)
                spec = OPERATIONS[(node.type, node.version, node.operation)]
                if node.type in {"if", "filter"}:
                    unresolved = node.config["condition"]
                    config = {
                        **resolve_inputs(
                            {
                                key: value
                                for key, value in node.config.items()
                                if key != "condition"
                            },
                            incoming,
                            outputs,
                        ),
                        "condition": unresolved,
                    }
                else:
                    config = resolve_inputs(node.config, incoming, outputs)
                config = spec.config.model_validate(config).model_dump(mode="json")
                node_run.inspection = {
                    "parents": request.active_parents,
                    "input": preview(
                        config["input"]
                        if node.type in {"code", "subworkflow"}
                        else {"incoming": incoming, "parameters": config}
                    ),
                }
                return self.evaluate(
                    db, run, node_run, node.type, config, incoming, outputs, rows, graph, request
                )
            except ApiError as error:
                return self.error(db, run, node_run, error.code, str(error.detail))
            except (MappingError, ValidationError, KeyError):
                return self.error(
                    db,
                    run,
                    node_run,
                    "invalid_node_inputs",
                    "Resolve the node's required input mappings.",
                )

    @activity.defn(name="flowcraft.resume")
    def resume(self, request: StepRequest) -> StepOutcome:
        with self.sessions.begin() as db:
            run = run_for(db, request.run_id, lock=True)
            if run.cancel_requested:
                return StepOutcome(None, aborted=True)
            node_run = db.get_one(NodeRun, (run.id, request.node_id))
            node = next(
                item
                for item in Graph.model_validate(run.snapshot).nodes
                if item.id == node_run.node_id
            )
            if node_run.status != "waiting":
                return self.state(db, run, node_run, node.type)
            try:
                authorize_run(db, run)
            except ApiError as error:
                return self.error(db, run, node_run, error.code, str(error.detail))
            if node.type == "approval":
                approval = approval_for(db, run.id, node.id, lock=True)
                expire_approval(db, run, approval)
                if approval.status == "pending":
                    return self.state(db, run, node_run, node.type)
                return self.complete(
                    db,
                    run,
                    node_run,
                    approval.status,
                    {
                        "review": approval.review,
                        "reviewer_user_id": approval.reviewer_user_id,
                        "note": approval.note,
                    },
                )
            if node.type == "wait":
                return self.complete(
                    db,
                    run,
                    node_run,
                    "main",
                    {
                        "record": node_run.state["incoming"],
                        "resumed_at": utcnow().isoformat(),
                    },
                )
            children = [db.get_one(Run, child) for child in node_run.state["child_ids"]]
            if any(child.status != "succeeded" for child in children):
                return self.error(
                    db, run, node_run, "child_workflow_failed", "A child workflow did not succeed."
                )
            results = [self.child_result(db, child) for child in children]
            output = (
                {"result": results[0]}
                if node.type == "subworkflow"
                else {
                    "results": results,
                    "item_count": len(results),
                }
            )
            return self.complete(db, run, node_run, "main", output)

    @staticmethod
    def results(db, run_id):
        return {
            row.node_id: row for row in db.scalars(select(NodeRun).where(NodeRun.run_id == run_id))
        }

    def state(self, db, run, node_run, kind):
        if node_run.status == "waiting":
            if kind == "approval":
                approval = approval_for(db, run.id, node_run.node_id)
                return StepOutcome(
                    None,
                    approval_id=approval.id,
                    resume_at=utc_timestamp(approval.expires_at).isoformat(),
                )
            if kind == "wait":
                return StepOutcome(None, resume_at=node_run.state["resume_at"])
            return StepOutcome(
                None,
                child_ids=node_run.state["child_ids"],
                concurrency=node_run.state["concurrency"],
            )
        return StepOutcome(
            node_run.port,
            routes=node_run.state.get("routes", [])
            if kind == "parallel_split" and node_run.state
            else [],
        )

    def evaluate(self, db, run, node_run, kind, config, incoming, outputs, rows, graph, request):
        if kind == "if":
            port = "true" if evaluate_condition(config["condition"], incoming, outputs) else "false"
            return self.complete(db, run, node_run, port, {"record": incoming})
        if kind == "filter":
            items = [
                item
                for item in config["items"]
                if evaluate_condition(config["condition"], item, outputs)
            ]
            return self.complete(
                db, run, node_run, "main", {"items": items, "matched_count": len(items)}
            )
        if kind == "set_fields":
            if (
                config["mode"] == "merge"
                and incoming is not None
                and not isinstance(incoming, dict)
            ):
                raise MappingError("Merge expects an object.")
            record = (
                {**(incoming or {}), **config["fields"]}
                if config["mode"] == "merge"
                else config["fields"]
            )
            return self.complete(db, run, node_run, "main", {"record": record})
        if kind == "parallel_split":
            return self.complete(
                db, run, node_run, "main", {"record": incoming}, routes=config["branches"]
            )
        if kind == "join":
            return self.join(db, run, node_run, config, rows, graph, request.active_parents)
        if kind == "code":
            return self.complete(
                db, run, node_run, "main", {"result": code_transform(self.settings, config)}
            )
        if kind == "wait":
            resume_at = (
                utcnow() + timedelta(seconds=config["seconds"])
                if config["mode"] == "duration"
                else datetime.fromisoformat(config["resume_at"])
            )
            node_run.status = "waiting"
            node_run.state = {"incoming": incoming, "resume_at": resume_at.isoformat()}
            record_event(
                db, run, "node_waiting", node_id=node_run.node_id, resume_at=resume_at.isoformat()
            )
            return self.state(db, run, node_run, kind)
        if kind == "approval":
            new_approval(db, run, node_run.node_id, config, self.settings.max_approval_seconds)
            node_run.status = "waiting"
            return self.state(db, run, node_run, kind)
        return self.children(db, run, node_run, kind, config)

    def join(self, db, run, node_run, config, rows, graph, active_parents):
        split_id = config["split_node_id"]
        successors, _ = graph_paths(graph)
        branches = {}
        for edge in graph.edges:
            if edge.source != split_id:
                continue
            visited = reachable(edge.target, successors, stop=node_run.node_id)
            last = [
                rows[parent]
                for parent in active_parents
                if parent in visited or (parent == split_id and edge.target == node_run.node_id)
            ]
            if last:
                if len(last) == 1:
                    result = last[0].error if last[0].port == "error" else last[0].data
                else:
                    result = {
                        row.node_id: (row.error if row.port == "error" else row.data)
                        for row in last
                    }
                if not any(row.port == "error" for row in last):
                    branches[edge.port] = {"status": "succeeded", "data": result}
                    continue
            failure = next(
                (rows[item].error for item in sorted(visited) if item in rows and rows[item].error),
                None,
            )
            if failure is not None and config["failure_policy"] == "fail":
                return self.error(
                    db, run, node_run, "branch_failed", f"The {edge.port} branch did not succeed."
                )
            branches[edge.port] = (
                {"status": "failed", "error": failure} if failure else {"status": "skipped"}
            )
        return self.complete(db, run, node_run, "main", {"branches": branches})

    def children(self, db, run, node_run, kind, config):
        version_id = (
            config["workflow_version_id"]
            if kind == "subworkflow"
            else config["body_workflow_version_id"]
        )
        selected = db.execute(
            select(Workflow, WorkflowVersion)
            .join(WorkflowVersion)
            .where(
                WorkflowVersion.id == version_id,
                Workflow.workspace_id == run.workspace_id,
                Workflow.archived.is_(False),
            )
        ).one_or_none()
        if selected is None:
            raise ApiError(
                404,
                "child_version_unavailable",
                "Select a published workflow version in this workspace.",
            )
        workflow, version = selected
        ancestor = run
        while ancestor is not None:
            if ancestor.workflow_id == workflow.id:
                raise ApiError(
                    422, "recursive_subworkflow", "A workflow cannot call one of its ancestors."
                )
            ancestor = db.get(Run, ancestor.parent_run_id) if ancestor.parent_run_id else None
        if kind == "subworkflow":
            inputs, concurrency = [config["input"]], 1
        else:
            limit = min(config["max_items"], self.settings.max_loop_items)
            if len(config["items"]) > limit:
                raise ApiError(
                    422, "loop_limit_exceeded", "The input exceeds the configured loop limit."
                )
            inputs = [{"item": item, "index": index} for index, item in enumerate(config["items"])]
            concurrency = min(config["concurrency"], self.settings.max_concurrent_branches)
        if not inputs:
            return self.complete(db, run, node_run, "main", {"results": [], "item_count": 0})
        children = [
            enqueue_run(
                db,
                workflow,
                run.user_id,
                mode="subworkflow",
                graph=version.graph,
                revision=version.revision,
                input_data=payload,
                version=version,
                parent_run_id=run.id,
                dispatch=False,
            ).id
            for payload in inputs
        ]
        node_run.status = "waiting"
        node_run.state = {"child_ids": children, "concurrency": concurrency}
        record_event(
            db, run, "child_workflows_started", node_id=node_run.node_id, count=len(children)
        )
        return self.state(db, run, node_run, kind)

    def child_result(self, db, run):
        rows = self.results(db, run.id)
        outgoing = {
            edge["from"]
            for edge in run.snapshot["edges"]
            if edge["to"] in rows and rows[edge["to"]].status == "succeeded"
        }
        results = {
            key: row.data
            for key, row in rows.items()
            if row.status == "succeeded" and key not in outgoing
        }
        return next(iter(results.values())) if len(results) == 1 else results

    @staticmethod
    def complete(db, run, node, port, data, *, routes=None):
        node.status = "succeeded"
        node.port = port
        node.data = data
        node.state = {"routes": routes} if routes else None
        node.finished_at = utcnow()
        record_event(db, run, "node_succeeded", node_id=node.node_id, port=port)
        return StepOutcome(port, routes=routes or [])

    @staticmethod
    def error(db, run, node, code, message):
        node.status = "failed"
        node.port = "error"
        node.error = {"code": code, "message": message, "retryable": False}
        node.finished_at = utcnow()
        record_event(db, run, "node_failed", node_id=node.node_id, error=node.error)
        return StepOutcome("error")
