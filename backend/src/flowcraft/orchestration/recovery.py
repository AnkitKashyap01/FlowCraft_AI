from sqlalchemy import select

from flowcraft.ai.models import AgentToolInvocation
from flowcraft.api.errors import ApiError
from flowcraft.orchestration.models import ActionAttempt, NodeRun, Run
from flowcraft.orchestration.store import record_event
from flowcraft.workflows.schemas import Graph


def reusable_results(db, source: Run, graph: Graph) -> list[NodeRun]:
    original = Graph.model_validate(source.snapshot)
    rows = db.scalars(select(NodeRun).where(NodeRun.run_id == source.id)).all()
    completed = {
        row.node_id: row for row in rows if row.status in {"succeeded", "disabled"} and row.port
    }
    old_nodes = {node.id: node for node in original.nodes}
    new_nodes = {node.id: node for node in graph.nodes}
    old_edges = [(edge.source, edge.port, edge.target) for edge in original.edges]
    new_edges = [(edge.source, edge.port, edge.target) for edge in graph.edges]
    reusable = {}
    pending = completed.keys() & old_nodes.keys()
    while pending:
        ready = {
            node_id
            for node_id in pending
            if not any(parent in pending for parent, _, target in old_edges if target == node_id)
        }
        if not ready:
            break
        for node_id in sorted(ready):
            node = new_nodes.get(node_id)
            row = completed[node_id]
            inputs = [(parent, port) for parent, port, target in old_edges if target == node_id]
            parents = (row.inspection or {}).get("parents")
            if parents is None:
                parents = [
                    parent
                    for parent, port in inputs
                    if parent in completed
                    and (
                        completed[parent].port == port
                        or port in (completed[parent].state or {}).get("routes", [])
                    )
                ]
            if (
                node is not None
                and node.model_dump(exclude={"display_name"})
                == old_nodes[node_id].model_dump(exclude={"display_name"})
                and inputs
                == [(parent, port) for parent, port, target in new_edges if target == node_id]
                and all(parent in reusable for parent in parents)
                and (node_id in original.pinned_data) == (node_id in graph.pinned_data)
                and original.pinned_data.get(node_id) == graph.pinned_data.get(node_id)
            ):
                reusable[node_id] = row
        pending -= ready

    if (completed.keys() & old_nodes.keys()) - reusable.keys():
        raise ApiError(
            409,
            "retry_completed_steps_changed",
            "This revision cannot reuse completed steps. Retry with the original workflow or debug in the editor.",
        )
    tool_owners = {
        invocation.node_id: invocation.agent_node_id
        for invocation in db.scalars(
            select(AgentToolInvocation).where(AgentToolInvocation.run_id == source.id)
        )
    }
    attempts = db.scalars(select(ActionAttempt).where(ActionAttempt.run_id == source.id))
    if any(tool_owners.get(item.node_id, item.node_id) not in reusable for item in attempts):
        raise ApiError(
            409,
            "retry_write_requires_review",
            "An unfinished step attempted an external write. Review the target system before running again.",
        )
    if db.scalar(select(Run.id).where(Run.parent_run_id == source.id).limit(1)):
        raise ApiError(
            409,
            "retry_child_workflow_unsupported",
            "This execution started a child workflow. Inspect its executions before running again.",
        )
    return list(reusable.values())


def copy_completed_results(db, run: Run, results: list[NodeRun]) -> None:
    for row in results:
        db.add(
            NodeRun(
                run_id=run.id,
                node_id=row.node_id,
                status=row.status,
                port=row.port,
                data=row.data,
                state={"routes": row.state["routes"]}
                if row.state and "routes" in row.state
                else None,
                inspection={**(row.inspection or {}), "reused": True},
                started_at=row.started_at,
                finished_at=row.finished_at,
            )
        )
        record_event(db, run, "node_result_reused", node_id=row.node_id, port=row.port)
