from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from flowcraft.db.models import Base
from flowcraft.workflows.models import Document


class AgentToolInvocation(Base):
    __tablename__ = "agent_tool_invocations"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    node_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    agent_node_id: Mapped[str] = mapped_column(String(100))
    node: Mapped[dict] = mapped_column(Document)
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("approvals.id"))
