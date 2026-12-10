import uuid
from datetime import date, datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ReimbursementRequest(Base):
    __tablename__ = "reimbursement_requests"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("projects.id", ondelete="RESTRICT"), index=True
    )
    requester_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    client_token: Mapped[uuid.UUID] = mapped_column()
    request_hash: Mapped[str] = mapped_column(sa.String(64))
    document_fingerprint: Mapped[str] = mapped_column(sa.String(64), index=True)
    title: Mapped[str] = mapped_column(sa.String(250))
    description: Mapped[str] = mapped_column(sa.Text)
    amount: Mapped[Decimal] = mapped_column(sa.Numeric(24, 6))
    currency: Mapped[str] = mapped_column(sa.String(3))
    request_kind: Mapped[str] = mapped_column(
        sa.String(20), server_default="REIMBURSEMENT", index=True
    )
    paid_on: Mapped[date | None] = mapped_column(sa.Date)
    personally_paid: Mapped[bool] = mapped_column(sa.Boolean)
    payout_method: Mapped[str | None] = mapped_column(sa.String(10))
    payout_encrypted: Mapped[str | None] = mapped_column(sa.Text)
    status: Mapped[str] = mapped_column(sa.String(20), server_default="SUBMITTED", index=True)
    evidence_kind: Mapped[str] = mapped_column(sa.String(20))
    document_number: Mapped[str] = mapped_column(sa.String(250))
    document_date: Mapped[date] = mapped_column(sa.Date)
    seller_name: Mapped[str] = mapped_column(sa.String(250))
    seller_tax_id: Mapped[str | None] = mapped_column(sa.String(80))
    buyer_nip: Mapped[str | None] = mapped_column(sa.String(10))
    document_gross_amount: Mapped[Decimal] = mapped_column(sa.Numeric(24, 6))
    document_currency: Mapped[str] = mapped_column(sa.String(3))
    ksef_number: Mapped[str | None] = mapped_column(sa.String(35))
    file_object_key: Mapped[str | None] = mapped_column(sa.String(100), unique=True)
    file_name: Mapped[str | None] = mapped_column(sa.String(250))
    file_size: Mapped[int | None] = mapped_column(sa.Integer)
    file_sha256: Mapped[str | None] = mapped_column(sa.String(64), index=True)
    review_flags: Mapped[list[str]] = mapped_column(JSONB, server_default="[]")
    approval_policy: Mapped[str | None] = mapped_column(sa.String(3))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now(), index=True
    )
    __table_args__ = (
        sa.UniqueConstraint("requester_id", "client_token", name="uq_reimbursement_submission"),
        sa.CheckConstraint(
            "amount > 0 AND amount < 'Infinity'::numeric AND document_gross_amount "
            "> 0 AND document_gross_amount < 'Infinity'::numeric",
            name="reimbursement_amount",
        ),
        sa.CheckConstraint(
            "currency ~ '^[A-Z]{3}$' AND document_currency ~ '^[A-Z]{3}$'",
            name="reimbursement_currency",
        ),
        sa.CheckConstraint(
            "length(trim(title)) > 0 AND length(trim(description)) > 0", name="reimbursement_text"
        ),
        sa.CheckConstraint(
            "(request_kind = 'REIMBURSEMENT' AND personally_paid AND paid_on IS NOT NULL "
            "AND payout_method IS NOT NULL AND payout_encrypted IS NOT NULL) OR "
            "(request_kind = 'TRANSFER' AND NOT personally_paid AND paid_on IS NULL "
            "AND payout_method IS NULL AND payout_encrypted IS NULL)",
            name="reimbursement_request_kind",
        ),
        sa.CheckConstraint(
            "payout_method IN ('TRANSFER', 'BLIK') AND (payout_method <> 'BLIK' OR "
            "currency = 'PLN')",
            name="reimbursement_payout",
        ),
        sa.CheckConstraint("status = 'SUBMITTED'", name="reimbursement_status"),
        sa.CheckConstraint(
            "approval_policy IS NULL OR approval_policy IN ('ALL', 'ANY')",
            name="reimbursement_approval",
        ),
        sa.CheckConstraint(
            "(evidence_kind = 'INVOICE_FILE' AND file_object_key IS NOT NULL AND "
            "file_name IS NOT NULL AND file_size > 0 AND file_size <= 20971520 AND "
            "file_sha256 IS NOT NULL AND ksef_number IS NULL) OR (evidence_kind = "
            "'KSEF' AND file_object_key IS NULL AND file_name IS NULL AND file_size "
            "IS NULL AND file_sha256 IS NULL AND seller_tax_id IS NOT NULL)",
            name="reimbursement_evidence",
        ),
    )


class ReimbursementApprover(Base):
    __tablename__ = "reimbursement_approvers"
    request_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("reimbursement_requests.id", ondelete="RESTRICT"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
