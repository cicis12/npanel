"""Read-only admin user preview on the original authenticated session."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("auth_sessions", sa.Column("preview_user_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_auth_session_preview_user", "auth_sessions", "users", ["preview_user_id"], ["id"]
    )


def downgrade():
    op.drop_constraint("fk_auth_session_preview_user", "auth_sessions", type_="foreignkey")
    op.drop_column("auth_sessions", "preview_user_id")
