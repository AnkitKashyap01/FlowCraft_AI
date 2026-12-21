from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from flowcraft.db.models import Base, new_id
from flowcraft.workflows.models import Document


class Connection(Base):
    __tablename__ = "connections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
    )
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(50))
    label: Mapped[str] = mapped_column(String(120))
    encrypted_secret: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), server_default="ready")
    scopes: Mapped[list[str]] = mapped_column(Document, server_default=text("'[]'"))
    account_label: Mapped[str | None] = mapped_column(String(320))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ConnectionGrant(Base):
    __tablename__ = "connection_grants"

    connection_id: Mapped[str] = mapped_column(
        ForeignKey("connections.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )


class OAuthState(Base):
    __tablename__ = "oauth_states"

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    connection_id: Mapped[str] = mapped_column(
        ForeignKey("connections.id", ondelete="CASCADE"), index=True
    )
    session_digest: Mapped[str] = mapped_column(String(64))
    secret: Mapped[str] = mapped_column(Text)
    read_only: Mapped[bool]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
