"""Private reimbursement submissions and approval snapshots; no receipt evidence option."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("auth_audit", sa.Column("reference_id", sa.Uuid(), nullable=True))
    op.create_table(
        "reimbursement_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=True),
        sa.Column("requester_id", sa.UUID(), nullable=False),
        sa.Column("client_token", sa.Uuid(), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("document_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=250), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=24, scale=6), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("personally_paid", sa.Boolean(), nullable=False),
        sa.Column("payout_method", sa.String(length=10), nullable=False),
        sa.Column("payout_encrypted", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="SUBMITTED", nullable=False),
        sa.Column("evidence_kind", sa.String(length=20), nullable=False),
        sa.Column("document_number", sa.String(length=250), nullable=False),
        sa.Column("document_date", sa.Date(), nullable=False),
        sa.Column("seller_name", sa.String(length=250), nullable=False),
        sa.Column("seller_tax_id", sa.String(length=80), nullable=True),
        sa.Column("buyer_nip", sa.String(length=10), nullable=True),
        sa.Column("document_gross_amount", sa.Numeric(precision=24, scale=6), nullable=False),
        sa.Column("document_currency", sa.String(length=3), nullable=False),
        sa.Column("ksef_number", sa.String(length=35), nullable=True),
        sa.Column("file_object_key", sa.String(length=100), nullable=True),
        sa.Column("file_name", sa.String(length=250), nullable=True),
        sa.Column("file_size", sa.Integer(), nullable=True),
        sa.Column("file_sha256", sa.String(length=64), nullable=True),
        sa.Column(
            "review_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("approval_policy", sa.String(length=3), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(evidence_kind = 'INVOICE_FILE' AND file_object_key IS NOT NULL AND "
            "file_name IS NOT NULL AND file_size > 0 AND file_size <= 20971520 AND "
            "file_sha256 IS NOT NULL AND ksef_number IS NULL) OR (evidence_kind = "
            "'KSEF' AND file_object_key IS NULL AND file_name IS NULL AND file_size "
            "IS NULL AND file_sha256 IS NULL AND seller_tax_id IS NOT NULL)",
            name="reimbursement_evidence",
        ),
        sa.CheckConstraint(
            "amount > 0 AND amount < 'Infinity'::numeric AND document_gross_amount "
            "> 0 AND document_gross_amount < 'Infinity'::numeric",
            name="reimbursement_amount",
        ),
        sa.CheckConstraint(
            "approval_policy IS NULL OR approval_policy IN ('ALL', 'ANY')",
            name="reimbursement_approval",
        ),
        sa.CheckConstraint(
            "currency ~ '^[A-Z]{3}$' AND document_currency ~ '^[A-Z]{3}$'",
            name="reimbursement_currency",
        ),
        sa.CheckConstraint(
            "payout_method IN ('TRANSFER', 'BLIK') AND (payout_method <> 'BLIK' OR "
            "currency = 'PLN')",
            name="reimbursement_payout",
        ),
        sa.CheckConstraint("status = 'SUBMITTED'", name="reimbursement_status"),
        sa.CheckConstraint(
            "length(trim(title)) > 0 AND length(trim(description)) > 0", name="reimbursement_text"
        ),
        sa.CheckConstraint("personally_paid", name="reimbursement_personal_payment"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["requester_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("file_object_key"),
        sa.UniqueConstraint("requester_id", "client_token", name="uq_reimbursement_submission"),
    )
    op.create_index(
        op.f("ix_reimbursement_requests_created_at"),
        "reimbursement_requests",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_reimbursement_requests_document_fingerprint"),
        "reimbursement_requests",
        ["document_fingerprint"],
        unique=False,
    )
    op.create_index(
        op.f("ix_reimbursement_requests_file_sha256"),
        "reimbursement_requests",
        ["file_sha256"],
        unique=False,
    )
    op.create_index(
        op.f("ix_reimbursement_requests_project_id"),
        "reimbursement_requests",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_reimbursement_requests_requester_id"),
        "reimbursement_requests",
        ["requester_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_reimbursement_requests_status"), "reimbursement_requests", ["status"], unique=False
    )
    op.create_table(
        "reimbursement_approvers",
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["request_id"], ["reimbursement_requests.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("request_id", "user_id"),
    )
    op.execute("""
    CREATE FUNCTION guard_reimbursement_original() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'Submitted reimbursement originals cannot be rewritten';
    END;
    $$;
    CREATE TRIGGER reimbursement_original_guard BEFORE UPDATE OR DELETE ON reimbursement_requests
    FOR EACH ROW EXECUTE FUNCTION guard_reimbursement_original();
    CREATE TRIGGER reimbursement_approver_snapshot_guard BEFORE UPDATE OR DELETE
    ON reimbursement_approvers
    FOR EACH ROW EXECUTE FUNCTION guard_reimbursement_original();
    """)


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM reimbursement_requests) THEN
            RAISE EXCEPTION 'Cannot remove reimbursement submissions with retained evidence';
        END IF;
    END; $$;""")
    op.drop_table("reimbursement_approvers")
    op.drop_table("reimbursement_requests")
    op.drop_column("auth_audit", "reference_id")
    op.execute("DROP FUNCTION guard_reimbursement_original()")
