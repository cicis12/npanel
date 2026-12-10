"""Per-user read receipts for original submissions and individual request updates."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "request_reads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("update_id", sa.Uuid(), nullable=True),
        sa.Column("reimbursement_id", sa.Uuid(), nullable=True),
        sa.Column("signature_id", sa.Uuid(), nullable=True),
        sa.Column(
            "read_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["update_id"], ["request_updates.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["reimbursement_id"], ["reimbursement_requests.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["signature_id"], ["signature_requests.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "num_nonnulls(update_id, reimbursement_id, signature_id) = 1",
            name="request_read_target",
        ),
        sa.UniqueConstraint("user_id", "update_id", name="uq_read_update"),
        sa.UniqueConstraint("user_id", "reimbursement_id", name="uq_read_financial_submission"),
        sa.UniqueConstraint("user_id", "signature_id", name="uq_read_signature_submission"),
    )


def downgrade():
    # Receipts are inbox preferences; original requests and event histories stay intact.
    op.drop_table("request_reads")
