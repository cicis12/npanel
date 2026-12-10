"""Project icon metadata; existing projects use the Material folder icon."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("projects", sa.Column("icon_name", sa.String(64), server_default="folder"))
    op.add_column("projects", sa.Column("icon_object_key", sa.String(100)))
    op.add_column("projects", sa.Column("icon_content_type", sa.String(32)))
    op.create_unique_constraint("uq_project_icon_object_key", "projects", ["icon_object_key"])
    op.create_check_constraint(
        "project_icon",
        "projects",
        "(icon_name IS NOT NULL AND icon_object_key IS NULL AND icon_content_type IS NULL) OR "
        "(icon_name IS NULL AND icon_object_key IS NOT NULL AND icon_content_type IS NOT NULL "
        "AND icon_content_type IN ('image/png', 'image/svg+xml'))",
    )


def downgrade():
    op.drop_constraint("project_icon", "projects", type_="check")
    op.drop_constraint("uq_project_icon_object_key", "projects", type_="unique")
    for column in ("icon_content_type", "icon_object_key", "icon_name"):
        op.drop_column("projects", column)
