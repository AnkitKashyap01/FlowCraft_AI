"""Store step targets and redacted execution input previews."""

import sqlalchemy as sa
from alembic import op

from flowcraft.workflows.models import Document

revision = "0008_workflow_test_runs"
down_revision = "0007_http_destinations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("target_node_id", sa.String(100), nullable=True))
    op.add_column("node_runs", sa.Column("inspection", Document, nullable=True))


def downgrade() -> None:
    op.drop_column("node_runs", "inspection")
    op.drop_column("runs", "target_node_id")
