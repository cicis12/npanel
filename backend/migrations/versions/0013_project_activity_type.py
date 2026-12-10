"""Project paid/unpaid public-benefit activity badge."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    # Existing educational ticket projects were specified as paid public-benefit activity.
    op.add_column(
        "projects", sa.Column("activity_type", sa.String(6), nullable=False, server_default="PAID")
    )
    op.create_check_constraint(
        "project_activity_type", "projects", "activity_type IN ('PAID', 'UNPAID')"
    )


def downgrade():
    if op.get_bind().scalar(
        sa.text("SELECT EXISTS(SELECT 1 FROM projects WHERE activity_type='UNPAID')")
    ):
        raise RuntimeError("Cannot discard unpaid project classifications")
    op.drop_constraint("project_activity_type", "projects", type_="check")
    op.drop_column("projects", "activity_type")
