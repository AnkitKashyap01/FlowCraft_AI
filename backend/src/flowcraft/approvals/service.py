from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from flowcraft.api.errors import ApiError
from flowcraft.approvals.models import Approval
from flowcraft.db.models import Membership
from flowcraft.orchestration.control_logic import graph_paths, reachable
from flowcraft.orchestration.models import NodeRun, Run, utcnow
from flowcraft.orchestration.store import record_event, utc_timestamp
from flowcraft.workflows.catalog import OPERATIONS
from flowcraft.workflows.schemas import Graph


def new_approval(db: Session, run: Run, node_id: str, config: dict, maximum: int) -> Approval:
    assigned = list(dict.fromkeys(config["reviewer_user_ids"]))
    members = set(
        db.scalars(
            select(Membership.user_id).where(
                Membership.workspace_id == run.workspace_id,
                Membership.user_id.in_(assigned),
            )
        )
    )
    if members != set(assigned):
        raise ApiError(
            409, "reviewer_access_required", "Select reviewers who can access this workspace."
        )
    expiry = config["expires_in_seconds"]
    if expiry > maximum:
        raise ApiError(
            422, "approval_deadline_exceeds_limit", "Choose a shorter approval deadline."
        )
    review = Approval(
        workspace_id=run.workspace_id,
        run_id=run.id,
        node_id=node_id,
        title=config["title"][:250],
        reviewers=assigned,
        review=config["review"],
        expires_at=utcnow() + timedelta(seconds=expiry),
    )
    db.add(review)
    db.flush()
    record_event(db, run, "approval_requested", node_id=node_id, approval_id=review.id)
    return review


def approval_for(db: Session, run_id: str, node_id: str, *, lock=False) -> Approval | None:
    query = select(Approval).where(Approval.run_id == run_id, Approval.node_id == node_id)
    return db.scalar(query.with_for_update() if lock else query)


def expire_approval(db: Session, run: Run, approval: Approval) -> None:
    if approval.status == "pending" and utc_timestamp(approval.expires_at) <= utcnow():
        approval.status = "expired"
        approval.decided_at = utcnow()
        record_event(db, run, "approval_expired", node_id=approval.node_id, approval_id=approval.id)


def guard_write(db: Session, run: Run, node_id: str, config: dict) -> None:
    graph = Graph.model_validate(run.snapshot)
    successors, predecessors = graph_paths(graph)
    upstream = reachable(node_id, predecessors) - {node_id}
    if not upstream:
        return
    reviews = db.scalars(
        select(Approval).where(Approval.run_id == run.id, Approval.node_id.in_(upstream))
    )
    for review in reviews:
        if review.status != "approved":
            raise ApiError(
                409, "approval_required", "The upstream review did not authorize this write."
            )
        preceding = upstream & reachable(review.node_id, successors)
        writes = {
            node.id
            for node in graph.nodes
            if node.id in preceding
            and OPERATIONS[(node.type, node.version, node.operation)].access == "write"
        }
        if writes and db.scalar(
            select(NodeRun.node_id)
            .where(
                NodeRun.run_id == run.id,
                NodeRun.node_id.in_(writes),
                NodeRun.status == "succeeded",
            )
            .limit(1)
        ):
            continue
        if not review.review or any(
            key not in config or config[key] != value for key, value in review.review.items()
        ):
            raise ApiError(
                409, "approval_payload_changed", "The proposed write changed after review."
            )
