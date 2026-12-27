from time import monotonic
from uuid import uuid4

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as OutputValidationError
from pydantic import Field, ValidationError, model_validator
from sqlalchemy.orm import sessionmaker
from temporalio import activity

from flowcraft.ai.context import bounded_context, redact
from flowcraft.ai.models import AgentToolInvocation
from flowcraft.ai.reasoning import Reasoner
from flowcraft.api.errors import ApiError
from flowcraft.approvals.models import Approval
from flowcraft.approvals.service import expire_approval, guard_write, new_approval
from flowcraft.connectors.service import CONNECTOR_KINDS, binding_check, performs_write
from flowcraft.core.config import Settings
from flowcraft.orchestration.control_logic import current_input
from flowcraft.orchestration.controls import ControlActivities
from flowcraft.orchestration.models import NodeRun, utcnow
from flowcraft.orchestration.preview import preview
from flowcraft.orchestration.store import authorize_run, record_event, run_for, utc_timestamp
from flowcraft.orchestration.wire import StepOutcome, StepRequest
from flowcraft.workflows.catalog import OPERATIONS
from flowcraft.workflows.mapping import MappingError, resolve_inputs
from flowcraft.workflows.schemas import Contract, Graph, Identifier, Node
from flowcraft.workflows.validation import references


class ToolCall(Contract):
    node_type: Identifier
    operation: Identifier
    connection_id: Identifier | None = None
    config: dict = Field(default_factory=dict)


class Decision(Contract):
    final: dict | None = None
    tool: ToolCall | None = None

    @model_validator(mode="after")
    def one_action(self):
        if (self.final is None) == (self.tool is None):
            raise ValueError("Choose one action")
        return self


class AgentActivities:
    def __init__(self, sessions: sessionmaker, settings: Settings):
        self.sessions = sessions
        self.settings = settings
        self.reasoner = Reasoner(settings)

    @activity.defn(name="flowcraft.agent")
    def step(self, request: StepRequest) -> StepOutcome:
        with self.sessions.begin() as db:
            run = run_for(db, request.run_id, lock=True)
            if run.cancel_requested:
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
                record_event(db, run, "node_started", node_id=request.node_id)
            if node_run.status not in {"running", "waiting"}:
                return StepOutcome(node_run.port)
            try:
                authorize_run(db, run)
                if not node_run.state:
                    node_run.state = self.initial_state(db, run, request)
                    node_run.inspection = {
                        "parents": request.active_parents,
                        "input": preview(node_run.state["config"]["input"]),
                    }
                return self.advance(db, run, node_run)
            except ApiError as error:
                return ControlActivities.error(db, run, node_run, error.code, str(error.detail))
            except (ValidationError, MappingError, OutputValidationError, RecursionError):
                return ControlActivities.error(
                    db,
                    run,
                    node_run,
                    "invalid_ai_result",
                    "The agent produced an invalid action or output.",
                )

    def initial_state(self, db, run, request):
        graph = Graph.model_validate(run.snapshot)
        node = next(item for item in graph.nodes if item.id == request.node_id)
        rows = ControlActivities.results(db, run.id)
        results = {
            key: row.error if row.port == "error" else row.data
            for key, row in rows.items()
            if row.port
        }
        config = (
            OPERATIONS[("ai_agent", node.version, None)]
            .config.model_validate(
                {
                    **resolve_inputs(
                        {
                            key: value
                            for key, value in node.config.items()
                            if key != "output_schema"
                        },
                        current_input(request.active_parents, results),
                        results,
                    ),
                    "output_schema": node.config["output_schema"],
                },
            )
            .model_dump(mode="json")
        )
        return {
            "config": config,
            "iteration": 0,
            "remaining_seconds": config["timeout_seconds"],
            "observations": [],
            "pending": None,
        }

    def advance(self, db, run, node_run):
        state = dict(node_run.state)
        config = state["config"]
        if pending := state["pending"]:
            invocation = db.get_one(AgentToolInvocation, (run.id, pending))
            if invocation.approval_id:
                approval = db.get_one(Approval, invocation.approval_id)
                expire_approval(db, run, approval)
                if approval.status == "pending":
                    node_run.status = "waiting"
                    return StepOutcome(
                        None,
                        approval_id=approval.id,
                        resume_at=utc_timestamp(approval.expires_at).isoformat(),
                    )
                if approval.status != "approved":
                    raise ApiError(
                        409, "ai_tool_not_approved", "The tool action was rejected or expired."
                    )
            tool_output = db.get(NodeRun, (run.id, invocation.node_id))
            if tool_output is None or tool_output.status == "running":
                node_run.status = "waiting"
                return StepOutcome(
                    None,
                    tool_node_id=invocation.node_id,
                    tool_queue=self.settings.temporal_connector_queue,
                )
            if tool_output.status == "needs_review":
                node_run.status = "needs_review"
                node_run.error = tool_output.error
                node_run.finished_at = utcnow()
                return StepOutcome(None, review_required=True)
            state["observations"] = [
                *state["observations"],
                redact(
                    tool_output.error if tool_output.port == "error" else tool_output.data,
                ),
            ]
            state["pending"] = None

        if (
            state["iteration"] >= min(config["max_steps"], self.settings.max_ai_tool_steps)
            or state["remaining_seconds"] <= 0
        ):
            raise ApiError(
                409,
                "agent_budget_exhausted",
                "The agent reached its configured step or time limit.",
            )
        started = monotonic()
        tools = []
        for granted in config["tools"]:
            operation = OPERATIONS.get((granted["node_type"], 1, granted["operation"]))
            if operation is None or operation.credential not in CONNECTOR_KINDS:
                continue
            tools.append(
                {
                    "node_type": granted["node_type"],
                    "operation": granted["operation"],
                    "connection_id": granted["connection_id"],
                    "input_schema": operation.config.model_json_schema(),
                }
            )
        context = bounded_context(
            {
                "task": config["task"],
                "input": redact(config["input"]),
                "output_schema": config["output_schema"],
                "tools": tools,
                "observations": state["observations"],
            }
        )
        raw = self.reasoner.decide(
            f"{run.id}:{node_run.node_id}:{state['iteration']}",
            context,
            state["remaining_seconds"],
        )
        state["iteration"] += 1
        state["remaining_seconds"] -= monotonic() - started
        if state["remaining_seconds"] <= 0:
            raise ApiError(
                409, "agent_budget_exhausted", "The model exceeded the configured time limit."
            )
        if not config["tools"] and "final" not in raw and "tool" not in raw:
            raw = {"final": raw}
        decision = Decision.model_validate(raw)
        if decision.final is not None:
            Draft202012Validator(config["output_schema"]).validate(decision.final)
            node_run.state = None
            return ControlActivities.complete(db, run, node_run, "main", decision.final)
        return self.propose_tool(db, run, node_run, state, decision.tool)

    def propose_tool(self, db, run, node_run, state, call):
        spec = OPERATIONS.get((call.node_type, 1, call.operation))
        grant = next(
            (
                item
                for item in state["config"]["tools"]
                if (item["node_type"], item["operation"], item["connection_id"])
                == (
                    call.node_type,
                    call.operation,
                    call.connection_id,
                )
            ),
            None,
        )
        if grant is None or spec is None or spec.credential not in CONNECTOR_KINDS:
            raise ApiError(
                403,
                "ai_tool_not_allowed",
                "This tool and connection were not granted to the agent.",
            )
        if any(references(call.config)):
            raise ApiError(422, "ai_tool_invalid_input", "Tool arguments must use resolved values.")
        writes = performs_write(spec, call.config)
        if writes:
            guard_write(db, run, node_run.node_id, call.config)
        node = Node(
            id="tool-" + uuid4().hex,
            type=call.node_type,
            version=1,
            operation=call.operation,
            connection_id=call.connection_id,
            config=spec.config.model_validate(call.config).model_dump(mode="json"),
        )
        if requirements := binding_check(db, run.workspace_id, node, spec, run.user_id):
            issue = requirements[0]
            raise ApiError(409, issue.code, issue.message)
        invocation = AgentToolInvocation(
            run_id=run.id,
            node_id=node.id,
            agent_node_id=node_run.node_id,
            node=node.model_dump(mode="json"),
        )
        state["pending"] = node.id
        node_run.state = state
        node_run.status = "waiting"
        record_event(
            db,
            run,
            "agent_tool_requested",
            node_id=node_run.node_id,
            tool_node_id=node.id,
            operation=spec.label,
        )
        if writes and grant["require_approval"]:
            approval = new_approval(
                db,
                run,
                node.id,
                {
                    "title": f"Approve {spec.label} {spec.name.replace('_', ' ')}",
                    "reviewer_user_ids": grant["reviewer_user_ids"] or [run.user_id],
                    "review": node.config,
                    "expires_in_seconds": self.settings.max_approval_seconds,
                },
                self.settings.max_approval_seconds,
            )
            invocation.approval_id = approval.id
            db.add(invocation)
            return StepOutcome(
                None,
                approval_id=approval.id,
                resume_at=utc_timestamp(approval.expires_at).isoformat(),
            )
        db.add(invocation)
        return StepOutcome(
            None, tool_node_id=node.id, tool_queue=self.settings.temporal_connector_queue
        )
