"""Private signature request originals and project approval snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "signature_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("requester_id", sa.Uuid(), nullable=False),
        sa.Column("client_token", sa.Uuid(), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("title", sa.String(250), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), server_default="SUBMITTED", nullable=False),
        sa.Column("file_object_key", sa.String(100), nullable=False),
        sa.Column("file_name", sa.String(250), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("approval_policy", sa.String(3), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["requester_id"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("requester_id", "client_token", name="uq_signature_submission"),
        sa.UniqueConstraint("file_object_key"),
        sa.CheckConstraint("status = 'SUBMITTED'", name="signature_status"),
        sa.CheckConstraint(
            "length(trim(title)) > 0 AND length(trim(description)) > 0", name="signature_text"
        ),
        sa.CheckConstraint("file_size > 0 AND file_size <= 20971520", name="signature_file_size"),
        sa.CheckConstraint(
            "approval_policy IS NULL OR approval_policy IN ('ALL', 'ANY')",
            name="signature_approval",
        ),
    )
    for column in ("project_id", "requester_id", "status", "created_at"):
        op.create_index(f"ix_signature_requests_{column}", "signature_requests", [column])
    op.create_table(
        "signature_approvers",
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("request_id", "user_id"),
        sa.ForeignKeyConstraint(["request_id"], ["signature_requests.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
    )
    op.execute("""
    CREATE FUNCTION guard_signature_original() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'Submitted signature originals cannot be rewritten';
    END;
    $$;
    CREATE TRIGGER signature_original_guard BEFORE UPDATE OR DELETE ON signature_requests
    FOR EACH ROW EXECUTE FUNCTION guard_signature_original();
    CREATE TRIGGER signature_approver_snapshot_guard BEFORE UPDATE OR DELETE ON signature_approvers
    FOR EACH ROW EXECUTE FUNCTION guard_signature_original();
    """)


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM signature_requests) THEN
            RAISE EXCEPTION 'Cannot remove signature requests with retained documents';
        END IF;
    END; $$;""")
    op.drop_table("signature_approvers")
    op.drop_table("signature_requests")
    op.execute("DROP FUNCTION guard_signature_original()")
