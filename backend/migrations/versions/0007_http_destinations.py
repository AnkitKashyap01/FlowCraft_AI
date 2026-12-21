"""Scope approved HTTP destinations to workspaces."""

import sqlalchemy as sa
from alembic import op

revision = "0007_http_destinations"
down_revision = "0006_ai_agent_tools"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "http_destinations",
        sa.Column(
            "workspace_id",
            sa.String(32),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("host", sa.String(253), primary_key=True),
    )


def downgrade() -> None:
    op.drop_table("http_destinations")
