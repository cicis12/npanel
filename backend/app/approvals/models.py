import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class RequestWorkflow(Base):
    __tablename__ = "request_workflows"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    reimbursement_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("reimbursement_requests.id", ondelete="RESTRICT"), unique=True
    )
    signature_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("signature_requests.id", ondelete="RESTRICT"), unique=True
    )
    approval_policy: Mapped[str] = mapped_column(sa.String(3))
    legacy_rejection_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey(
            "request_updates.id",
            ondelete="RESTRICT",
            use_alter=True,
            name="fk_workflow_legacy_rejection",
        )
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()")
    )
    __table_args__ = (
        sa.CheckConstraint(
            "num_nonnulls(reimbursement_id, signature_id) = 1", name="workflow_target"
        ),
        sa.CheckConstraint("approval_policy IN ('ALL', 'ANY')", name="workflow_policy"),
    )


class WorkflowApprover(Base):
    __tablename__ = "workflow_approvers"
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("request_workflows.id", ondelete="RESTRICT"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True, index=True
    )


class ApprovalDecision(Base):
    __tablename__ = "approval_decisions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("request_workflows.id", ondelete="RESTRICT"), index=True
    )
    approver_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"))
    decision: Mapped[str] = mapped_column(sa.String(6))
    automatic: Mapped[bool] = mapped_column(sa.Boolean, server_default=sa.false())
    reason_encrypted: Mapped[str | None] = mapped_column(sa.Text)
    client_token: Mapped[uuid.UUID] = mapped_column()
    request_hash: Mapped[str] = mapped_column(sa.String(64))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()")
    )
    __table_args__ = (
        sa.UniqueConstraint("workflow_id", "approver_id", name="uq_approval_decider"),
        sa.UniqueConstraint("workflow_id", "client_token", name="uq_approval_retry"),
        sa.CheckConstraint("decision IN ('ACCEPT', 'REJECT')", name="approval_choice"),
        sa.CheckConstraint(
            "(decision = 'REJECT' AND reason_encrypted IS NOT NULL AND "
            "length(reason_encrypted) > 0 AND NOT automatic) OR (decision = 'ACCEPT' "
            "AND reason_encrypted IS NULL)",
            name="approval_reason",
        ),
    )


class RequestDelivery(Base):
    __tablename__ = "request_deliveries"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    update_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("request_updates.id", ondelete="RESTRICT"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    role: Mapped[str | None] = mapped_column(sa.String(10), index=True)
    purpose: Mapped[str] = mapped_column(sa.String(10))
    __table_args__ = (
        sa.CheckConstraint("num_nonnulls(user_id, role) = 1", name="delivery_recipient"),
        sa.CheckConstraint("role IS NULL OR role IN ('ADMIN', 'ACCOUNTANT')", name="delivery_role"),
        sa.CheckConstraint(
            "purpose IN ('APPROVAL', 'PROCESSING', 'INFO')", name="delivery_purpose"
        ),
        sa.UniqueConstraint("update_id", "user_id", name="uq_delivery_user"),
        sa.UniqueConstraint("update_id", "role", name="uq_delivery_role"),
    )
