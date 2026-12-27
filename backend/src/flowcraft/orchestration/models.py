from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from flowcraft.db.models import Base, new_id
from flowcraft.workflows.models import Document


def utcnow() -> datetime:
    return datetime.now(UTC)


class Trigger(Base):
    __tablename__ = "triggers"
    __table_args__ = (Index("ix_triggers_due", "kind", "enabled", "next_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    workflow_id: Mapped[str] = mapped_column(
        ForeignKey("workflows.id", ondelete="CASCADE"), unique=True
    )
    version_id: Mapped[str] = mapped_column(ForeignKey("workflow_versions.id"))
    publisher_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(30))
    node_id: Mapped[str] = mapped_column(String(100))
    config: Mapped[dict] = mapped_column(Document)
    enabled: Mapped[bool] = mapped_column(default=True)
    next_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        UniqueConstraint("trigger_id", "dedup_key", name="unique_trigger_delivery"),
        Index("ix_runs_workspace_cursor", "workspace_id", "created_at", "id"),
        Index("ix_runs_trigger_status", "trigger_id", "status"),
        Index("ix_runs_retry_source", "retry_of_run_id", unique=True),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    workflow_id: Mapped[str] = mapped_column(ForeignKey("workflows.id", ondelete="CASCADE"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    version_id: Mapped[str | None] = mapped_column(ForeignKey("workflow_versions.id"))
    trigger_id: Mapped[str | None] = mapped_column(ForeignKey("triggers.id"))
    parent_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL", name="fk_runs_parent_run_id")
    )
    dedup_key: Mapped[str | None] = mapped_column(String(255))
    mode: Mapped[str] = mapped_column(String(20))
    trigger_kind: Mapped[str] = mapped_column(String(30))
    trigger_node_id: Mapped[str] = mapped_column(String(100))
    target_node_id: Mapped[str | None] = mapped_column(String(100))
    retry_of_run_id: Mapped[str | None] = mapped_column(String(32))
    replay_of_run_id: Mapped[str | None] = mapped_column(String(32))
    data_purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int]
    snapshot: Mapped[dict] = mapped_column(Document)
    input_data: Mapped[Any] = mapped_column(Document)
    status: Mapped[str] = mapped_column(String(24), default="queued")
    error: Mapped[dict | None] = mapped_column(Document)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    last_event: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NodeRun(Base):
    __tablename__ = "node_runs"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    node_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    status: Mapped[str] = mapped_column(String(24))
    port: Mapped[str | None] = mapped_column(String(100))
    data: Mapped[Any | None] = mapped_column(Document)
    state: Mapped[dict | None] = mapped_column(Document)
    inspection: Mapped[dict | None] = mapped_column(Document)
    error: Mapped[dict | None] = mapped_column(Document)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunEvent(Base):
    __tablename__ = "run_events"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    node_id: Mapped[str | None] = mapped_column(String(100))
    detail: Mapped[dict] = mapped_column(Document)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint("run_id", "kind", "event_key", name="unique_run_outbox_event_key"),
        Index("ix_outbox_ready", "delivered_at", "available_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))
    event_key: Mapped[str] = mapped_column(String(64), server_default="")
    attempts: Mapped[int] = mapped_column(default=0)
    lease: Mapped[str | None] = mapped_column(String(32))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ActionAttempt(Base):
    __tablename__ = "action_attempts"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    node_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    status: Mapped[str] = mapped_column(String(24))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
