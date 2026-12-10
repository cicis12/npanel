import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class SignatureRequest(Base):
    __tablename__ = "signature_requests"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("projects.id", ondelete="RESTRICT"), index=True
    )
    requester_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    client_token: Mapped[uuid.UUID] = mapped_column()
    request_hash: Mapped[str] = mapped_column(sa.String(64))
    title: Mapped[str] = mapped_column(sa.String(250))
    description: Mapped[str] = mapped_column(sa.Text)
    status: Mapped[str] = mapped_column(sa.String(20), server_default="SUBMITTED", index=True)
    file_object_key: Mapped[str] = mapped_column(sa.String(100), unique=True)
    file_name: Mapped[str] = mapped_column(sa.String(250))
    file_size: Mapped[int] = mapped_column(sa.Integer)
    file_sha256: Mapped[str] = mapped_column(sa.String(64))
    approval_policy: Mapped[str | None] = mapped_column(sa.String(3))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now(), index=True
    )
    __table_args__ = (
        sa.UniqueConstraint("requester_id", "client_token", name="uq_signature_submission"),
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


class SignatureApprover(Base):
    __tablename__ = "signature_approvers"
    request_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("signature_requests.id", ondelete="RESTRICT"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
