"""Track execution recovery and retained data."""

import sqlalchemy as sa
from alembic import op

revision = "0009_execution_recovery"
down_revision = "0008_workflow_test_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("retry_of_run_id", sa.String(32)))
    op.add_column("runs", sa.Column("replay_of_run_id", sa.String(32)))
    op.add_column("runs", sa.Column("data_purged_at", sa.DateTime(timezone=True)))
    op.create_index("ix_runs_retry_source", "runs", ["retry_of_run_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_runs_retry_source", table_name="runs")
    for column in ("data_purged_at", "replay_of_run_id", "retry_of_run_id"):
        op.drop_column("runs", column)
