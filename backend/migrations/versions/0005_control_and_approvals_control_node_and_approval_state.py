"""Control node and approval state"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005_control_and_approvals"
down_revision = "0004_oauth_connectors"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "approvals",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("workspace_id", sa.String(length=32), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("node_id", sa.String(length=100), nullable=False),
        sa.Column("title", sa.String(length=250), nullable=False),
        sa.Column(
            "reviewers",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "review",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewer_user_id", sa.String(length=32), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["reviewer_user_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "node_id", name="approval_for_run_node"),
    )
    op.create_index(op.f("ix_approvals_workspace_id"), "approvals", ["workspace_id"], unique=False)
    op.add_column(
        "node_runs",
        sa.Column(
            "state",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
    )
    with op.batch_alter_table("outbox_events") as batch:
        batch.add_column(sa.Column("event_key", sa.String(64), server_default="", nullable=False))
        batch.drop_constraint("unique_run_outbox_event", type_="unique")
        batch.create_unique_constraint(
            "unique_run_outbox_event_key", ["run_id", "kind", "event_key"]
        )
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("parent_run_id", sa.String(32), nullable=True))
        batch.create_foreign_key(
            "fk_runs_parent_run_id", "runs", ["parent_run_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_constraint("fk_runs_parent_run_id", type_="foreignkey")
        batch.drop_column("parent_run_id")
    op.execute(sa.text("DELETE FROM outbox_events WHERE kind = 'approval_decision'"))
    with op.batch_alter_table("outbox_events") as batch:
        batch.drop_constraint("unique_run_outbox_event_key", type_="unique")
        batch.create_unique_constraint("unique_run_outbox_event", ["run_id", "kind"])
        batch.drop_column("event_key")
    op.drop_column("node_runs", "state")
    op.drop_index("ix_approvals_workspace_id", table_name="approvals")
    op.drop_table("approvals")
