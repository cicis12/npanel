"""Append-only request review status history and encrypted accountant replies."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "request_updates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("reimbursement_id", sa.Uuid(), nullable=True),
        sa.Column("signature_id", sa.Uuid(), nullable=True),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("client_token", sa.Uuid(), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("status", sa.String(25), nullable=True),
        sa.Column("body_encrypted", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sequence"),
        sa.ForeignKeyConstraint(
            ["reimbursement_id"], ["reimbursement_requests.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["signature_id"], ["signature_requests.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("reimbursement_id", "client_token", name="uq_financial_update_token"),
        sa.UniqueConstraint("signature_id", "client_token", name="uq_signature_update_token"),
        sa.CheckConstraint(
            "num_nonnulls(reimbursement_id, signature_id) = 1", name="request_update_target"
        ),
        sa.CheckConstraint(
            "(kind = 'MESSAGE' AND status IS NULL AND body_encrypted IS NOT NULL) OR "
            "(kind = 'STATUS' AND status IS NOT NULL AND status IN "
            "('IN_REVIEW', 'NEEDS_INFORMATION', 'READY_FOR_APPROVAL', 'REJECTED'))",
            name="request_update_content",
        ),
    )
    for scope in ("financial", "signature"):
        op.create_index(
            f"ix_request_updates_{scope}_sequence",
            "request_updates",
            ["reimbursement_id" if scope == "financial" else "signature_id", "sequence"],
        )
    op.execute("""
    CREATE FUNCTION guard_request_update() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'Request messages and status history cannot be rewritten';
    END;
    $$;
    CREATE TRIGGER request_update_guard BEFORE UPDATE OR DELETE ON request_updates
    FOR EACH ROW EXECUTE FUNCTION guard_request_update();
    """)


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM request_updates) THEN
            RAISE EXCEPTION 'Cannot remove retained request messages or status history';
        END IF;
    END; $$;""")
    op.drop_table("request_updates")
    op.execute("DROP FUNCTION guard_request_update()")
