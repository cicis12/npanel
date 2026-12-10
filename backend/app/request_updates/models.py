import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class RequestUpdate(Base):
    __tablename__ = "request_updates"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    sequence: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(always=True), unique=True)
    reimbursement_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("reimbursement_requests.id", ondelete="RESTRICT")
    )
    signature_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("signature_requests.id", ondelete="RESTRICT")
    )
    author_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"))
    client_token: Mapped[uuid.UUID] = mapped_column()
    request_hash: Mapped[str] = mapped_column(sa.String(64))
    kind: Mapped[str] = mapped_column(sa.String(10))
    status: Mapped[str | None] = mapped_column(sa.String(25))
    decision_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey(
            "approval_decisions.id",
            ondelete="RESTRICT",
            use_alter=True,
            name="fk_update_approval_decision",
        ),
        unique=True,
    )
    body_encrypted: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()")
    )
    __table_args__ = (
        sa.CheckConstraint(
            "num_nonnulls(reimbursement_id, signature_id) = 1", name="request_update_target"
        ),
        sa.CheckConstraint(
            "(kind = 'MESSAGE' AND status IS NULL AND body_encrypted IS NOT NULL AND "
            "decision_id IS NULL) OR"
            "(kind = 'STATUS' AND status IS NOT NULL AND status IN "
            "('IN_REVIEW', 'NEEDS_INFORMATION', 'READY_FOR_APPROVAL', 'REJECTED', "
            "'IN_PROGRESS', 'CLOSED', 'COMPLETED') AND decision_id IS NULL) OR"
            "(kind = 'WORKFLOW' AND status IN ('IN_REVIEW', 'CLOSED') AND status IS "
            "NOT NULL AND decision_id IS NULL) OR"
            "(kind = 'DECISION' AND decision_id IS NOT NULL AND status IS NOT NULL AND "
            "status IN ('IN_REVIEW', 'IN_PROGRESS', 'CLOSED')) OR"
            "(kind = 'ROUTED' AND status = 'IN_PROGRESS' AND status IS NOT NULL AND "
            "decision_id IS NULL)",
            name="request_update_content",
        ),
        sa.UniqueConstraint("reimbursement_id", "client_token", name="uq_financial_update_token"),
        sa.UniqueConstraint("signature_id", "client_token", name="uq_signature_update_token"),
        sa.Index("ix_request_updates_financial_sequence", "reimbursement_id", "sequence"),
        sa.Index("ix_request_updates_signature_sequence", "signature_id", "sequence"),
    )


class RequestRead(Base):
    __tablename__ = "request_reads"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"))
    update_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("request_updates.id", ondelete="RESTRICT")
    )
    reimbursement_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("reimbursement_requests.id", ondelete="RESTRICT")
    )
    signature_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("signature_requests.id", ondelete="RESTRICT")
    )
    read_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (
        sa.CheckConstraint(
            "num_nonnulls(update_id, reimbursement_id, signature_id) = 1",
            name="request_read_target",
        ),
        sa.UniqueConstraint("user_id", "update_id", name="uq_read_update"),
        sa.UniqueConstraint("user_id", "reimbursement_id", name="uq_read_financial_submission"),
        sa.UniqueConstraint("user_id", "signature_id", name="uq_read_signature_submission"),
    )
