"""Distinguish unpaid supplier transfer requests from personal reimbursements."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "reimbursement_requests",
        sa.Column("request_kind", sa.String(20), server_default="REIMBURSEMENT", nullable=False),
    )
    op.create_index(
        "ix_reimbursement_requests_request_kind", "reimbursement_requests", ["request_kind"]
    )
    op.drop_constraint("reimbursement_personal_payment", "reimbursement_requests", type_="check")
    for column, datatype in (
        ("paid_on", sa.Date()),
        ("payout_method", sa.String(10)),
        ("payout_encrypted", sa.Text()),
    ):
        op.alter_column("reimbursement_requests", column, existing_type=datatype, nullable=True)
    op.create_check_constraint(
        "reimbursement_request_kind",
        "reimbursement_requests",
        "(request_kind = 'REIMBURSEMENT' AND personally_paid AND paid_on IS NOT NULL "
        "AND payout_method IS NOT NULL AND payout_encrypted IS NOT NULL) OR "
        "(request_kind = 'TRANSFER' AND NOT personally_paid AND paid_on IS NULL "
        "AND payout_method IS NULL AND payout_encrypted IS NULL)",
    )


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM reimbursement_requests WHERE request_kind = 'TRANSFER') THEN
            RAISE EXCEPTION 'Cannot remove retained transfer requests';
        END IF;
    END; $$;""")
    op.drop_constraint("reimbursement_request_kind", "reimbursement_requests", type_="check")
    for column, datatype in (
        ("paid_on", sa.Date()),
        ("payout_method", sa.String(10)),
        ("payout_encrypted", sa.Text()),
    ):
        op.alter_column("reimbursement_requests", column, existing_type=datatype, nullable=False)
    op.create_check_constraint(
        "reimbursement_personal_payment", "reimbursement_requests", "personally_paid"
    )
    op.drop_index("ix_reimbursement_requests_request_kind", "reimbursement_requests")
    op.drop_column("reimbursement_requests", "request_kind")
