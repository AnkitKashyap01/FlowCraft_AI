"""AI agent tool invocations"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006_ai_agent_tools"
down_revision = "0005_control_and_approvals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_tool_invocations",
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("node_id", sa.String(length=100), nullable=False),
        sa.Column("agent_node_id", sa.String(length=100), nullable=False),
        sa.Column(
            "node",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("approval_id", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["approvals.id"],
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("run_id", "node_id"),
    )


def downgrade() -> None:
    op.drop_table("agent_tool_invocations")
