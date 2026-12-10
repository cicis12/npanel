"""Retained accountant plans, exports and completion evidence."""

import uuid
from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class AccountingQueue(Base):
    __tablename__ = "accounting_queue"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("reimbursement_requests.id", ondelete="RESTRICT"), unique=True
    )
    document_key: Mapped[str] = mapped_column(sa.String(64), unique=True)
    entry_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("journal_entries.id", ondelete="RESTRICT"), unique=True
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("payable_invoices.id", ondelete="RESTRICT"), unique=True
    )
    liability_account_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("fiscal_accounts.id", ondelete="RESTRICT")
    )
    bank_account_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("fiscal_accounts.id", ondelete="RESTRICT")
    )
    payment_encrypted: Mapped[str] = mapped_column(sa.Text)
    created_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )


class PaymentExport(Base):
    __tablename__ = "payment_exports"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    client_token: Mapped[uuid.UUID] = mapped_column(unique=True)
    request_hash: Mapped[str] = mapped_column(sa.String(64))
    content_encrypted: Mapped[str] = mapped_column(sa.Text)
    sha256: Mapped[str] = mapped_column(sa.String(64))
    payment_date: Mapped[date] = mapped_column(sa.Date)
    created_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )


class PaymentExportItem(Base):
    __tablename__ = "payment_export_items"
    queue_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("accounting_queue.id", ondelete="RESTRICT"), primary_key=True
    )
    export_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("payment_exports.id", ondelete="RESTRICT"), index=True
    )


class RequestResolution(Base):
    __tablename__ = "request_resolutions"
    request_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("reimbursement_requests.id", ondelete="RESTRICT"), primary_key=True
    )
    outcome: Mapped[str] = mapped_column(sa.String(12))
    recognition_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("journal_entries.id", ondelete="RESTRICT")
    )
    payment_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("journal_entries.id", ondelete="RESTRICT"), unique=True
    )
    evidence_encrypted: Mapped[str] = mapped_column(sa.Text)
    created_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (
        sa.CheckConstraint("outcome IN ('REJECTED','MANUAL','SETTLED')", name="resolution_outcome"),
        sa.CheckConstraint(
            "outcome='REJECTED' OR "
            "(recognition_entry_id IS NOT NULL AND payment_entry_id IS NOT NULL)",
            name="resolution_entries",
        ),
    )


class AccountingPeriodLock(Base):
    __tablename__ = "accounting_period_locks"
    month: Mapped[date] = mapped_column(primary_key=True)
    created_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (sa.CheckConstraint("extract(day FROM month)=1", name="locked_month_start"),)


class BankEvidence(Base):
    __tablename__ = "bank_evidence"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("reimbursement_requests.id", ondelete="RESTRICT")
    )
    object_key: Mapped[str] = mapped_column(sa.String(100), unique=True)
    file_name: Mapped[str] = mapped_column(sa.String(250))
    size: Mapped[int] = mapped_column(sa.Integer)
    sha256: Mapped[str] = mapped_column(sa.String(64))
    created_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (
        sa.UniqueConstraint("request_id", "sha256"),
        sa.CheckConstraint("size>0 AND size<=20971520", name="bank_evidence_size"),
    )
