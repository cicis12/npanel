import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class AccountType(enum.StrEnum):
    ASSET = "ASSET"
    LIABILITY = "LIABILITY"
    EQUITY = "EQUITY"
    REVENUE = "REVENUE"
    EXPENSE = "EXPENSE"


class EntryStatus(enum.StrEnum):
    DRAFT = "DRAFT"
    POSTED = "POSTED"


class Side(enum.StrEnum):
    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


class ProjectStatus(enum.StrEnum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class ActivityType(enum.StrEnum):
    PAID = "PAID"
    UNPAID = "UNPAID"


class ApprovalPolicy(enum.StrEnum):
    ALL = "ALL"
    ANY = "ANY"


class RateSource(enum.StrEnum):
    PLN = "PLN"
    NBP = "NBP"
    ACTUAL = "ACTUAL"


def enum_column(enum_class, name):
    return sa.Enum(enum_class, name=name, native_enum=False, create_constraint=True)


class User(Base):
    """Stable identity retained when login access is disabled."""

    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(sa.String(320), unique=True)
    display_name: Mapped[str] = mapped_column(sa.String(200))
    password_hash: Mapped[str | None] = mapped_column(sa.Text)
    is_active: Mapped[bool] = mapped_column(sa.Boolean, server_default=sa.false())
    locale: Mapped[str] = mapped_column(sa.String(20), server_default="pl")
    totp_enabled: Mapped[bool] = mapped_column(sa.Boolean, server_default=sa.false())
    totp_secret: Mapped[str | None] = mapped_column(sa.Text)
    totp_pending_secret: Mapped[str | None] = mapped_column(sa.Text)
    totp_pending_expires_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    totp_last_step: Mapped[int | None] = mapped_column(sa.BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (
        sa.CheckConstraint("email = lower(email) AND length(trim(email)) > 0", name="user_email"),
        sa.CheckConstraint(
            "NOT totp_enabled OR (totp_secret IS NOT NULL AND password_hash IS NOT NULL)",
            name="user_totp_state",
        ),
    )


class FiscalAccount(Base):
    __tablename__ = "fiscal_accounts"
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(sa.String(50), unique=True)
    name: Mapped[str] = mapped_column(sa.String(250))
    type: Mapped[AccountType] = mapped_column(enum_column(AccountType, "account_type"))
    description: Mapped[str] = mapped_column(sa.Text, server_default="")
    is_configured: Mapped[bool] = mapped_column(sa.Boolean, server_default=sa.false())
    __table_args__ = (
        sa.CheckConstraint("code ~ '^[0-9]{3}(-[0-9]+)*$'", name="account_code"),
        sa.CheckConstraint("length(trim(name)) > 0", name="account_name"),
    )


class ProjectApprover(Base):
    __tablename__ = "project_approvers"
    project_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True, index=True
    )


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(sa.String(50), unique=True)
    name: Mapped[str] = mapped_column(sa.String(250))
    icon_name: Mapped[str | None] = mapped_column(
        sa.String(64).evaluates_none(), server_default="folder"
    )
    icon_object_key: Mapped[str | None] = mapped_column(sa.String(100), unique=True)
    icon_content_type: Mapped[str | None] = mapped_column(sa.String(32))
    start_date: Mapped[date] = mapped_column(sa.Date)
    end_date: Mapped[date | None] = mapped_column(sa.Date)
    status: Mapped[ProjectStatus] = mapped_column(
        enum_column(ProjectStatus, "project_status"), server_default="ACTIVE"
    )
    activity_type: Mapped[ActivityType] = mapped_column(
        enum_column(ActivityType, "project_activity_type"), server_default="PAID"
    )
    main_admin_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    approval_policy: Mapped[ApprovalPolicy] = mapped_column(
        enum_column(ApprovalPolicy, "approval_policy"), server_default="ALL"
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    approvers: Mapped[list[User]] = relationship(
        secondary="project_approvers", passive_deletes=True
    )
    __table_args__ = (
        sa.CheckConstraint("end_date IS NULL OR end_date >= start_date", name="project_dates"),
        sa.CheckConstraint("length(trim(code)) > 0", name="project_code"),
        sa.CheckConstraint("length(trim(name)) > 0", name="project_name"),
        sa.CheckConstraint(
            "(icon_name IS NOT NULL AND icon_object_key IS NULL AND icon_content_type IS NULL) OR "
            "(icon_name IS NULL AND icon_object_key IS NOT NULL AND icon_content_type IS NOT NULL "
            "AND icon_content_type IN ('image/png', 'image/svg+xml'))",
            name="project_icon",
        ),
    )


class JournalEntry(Base):
    __tablename__ = "journal_entries"
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    entry_type: Mapped[str] = mapped_column(sa.String(12), server_default="PK")
    entry_num: Mapped[str | None] = mapped_column(sa.String(80), unique=True)
    journal_position: Mapped[int | None] = mapped_column(sa.BigInteger, unique=True)
    document_reference: Mapped[str] = mapped_column(sa.String(250))
    document_date: Mapped[date] = mapped_column(sa.Date)
    operation_date: Mapped[date] = mapped_column(sa.Date)
    accounting_date: Mapped[date] = mapped_column(sa.Date, index=True)
    description: Mapped[str] = mapped_column(sa.Text)
    status: Mapped[EntryStatus] = mapped_column(
        enum_column(EntryStatus, "entry_status"), server_default="DRAFT", index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    posted_by: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    posted_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    lines: Mapped[list["JournalLine"]] = relationship(
        back_populates="entry", cascade="all, delete-orphan", passive_deletes=True
    )
    __table_args__ = (
        sa.CheckConstraint("entry_type ~ '^[A-Z][A-Z0-9_]{0,11}$'", name="entry_type_format"),
        sa.CheckConstraint("length(trim(document_reference)) > 0", name="document_reference"),
        sa.CheckConstraint("length(trim(description)) > 0", name="entry_description"),
        sa.CheckConstraint(
            "(status = 'DRAFT' AND entry_num IS NULL AND journal_position IS NULL "
            "AND posted_at IS NULL AND posted_by IS NULL) OR "
            "(status = 'POSTED' AND entry_num IS NOT NULL AND journal_position > 0 "
            "AND posted_at IS NOT NULL AND posted_by IS NOT NULL)",
            name="entry_posting_state",
        ),
    )


class JournalLine(Base):
    __tablename__ = "journal_lines"
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("journal_entries.id", ondelete="RESTRICT"), index=True
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("fiscal_accounts.id", ondelete="RESTRICT"), index=True
    )
    side: Mapped[Side] = mapped_column(enum_column(Side, "line_side"))
    currency: Mapped[str] = mapped_column(sa.String(3))
    amount_currency: Mapped[Decimal] = mapped_column(sa.Numeric(24, 6))
    exchange_rate: Mapped[Decimal] = mapped_column(sa.Numeric(20, 10))
    rate_source: Mapped[RateSource] = mapped_column(enum_column(RateSource, "rate_source"))
    rate_date: Mapped[date] = mapped_column(sa.Date)
    rate_reference: Mapped[str] = mapped_column(sa.String(250))
    amount: Mapped[Decimal] = mapped_column(sa.Numeric(20, 2))
    # Foundation-wide entries need not belong to an individual project.
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("projects.id", ondelete="RESTRICT"), index=True
    )
    entry: Mapped[JournalEntry] = relationship(back_populates="lines")
    __table_args__ = (
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="line_currency"),
        sa.CheckConstraint(
            "amount_currency > 0 AND amount_currency < 'Infinity'::numeric "
            "AND amount > 0 AND amount < 'Infinity'::numeric "
            "AND exchange_rate > 0 AND exchange_rate < 'Infinity'::numeric",
            name="line_positive_finite_amounts",
        ),
        sa.CheckConstraint("amount = round(amount_currency * exchange_rate, 2)", name="line_pln"),
        sa.CheckConstraint("length(trim(rate_reference)) > 0", name="line_rate_reference"),
        sa.CheckConstraint(
            "(currency = 'PLN' AND rate_source = 'PLN' AND exchange_rate = 1) OR "
            "(currency <> 'PLN' AND rate_source IN ('NBP', 'ACTUAL'))",
            name="line_rate_source",
        ),
    )


class JournalCounter(Base):
    """Transactional counters: posting rollbacks also roll back number allocation."""

    __tablename__ = "journal_counters"
    key: Mapped[str] = mapped_column(sa.String(80), primary_key=True)
    value: Mapped[int] = mapped_column(sa.BigInteger)
    __table_args__ = (sa.CheckConstraint("value > 0", name="counter_positive"),)


class BudgetAccount(Base):
    """Explicit report classification, separate from the foundation's chart of accounts."""

    __tablename__ = "budget_accounts"
    account_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("fiscal_accounts.id", ondelete="RESTRICT"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(sa.String(10))
    __table_args__ = (
        sa.CheckConstraint("kind IN ('CASH', 'PAYABLE')", name="budget_account_kind"),
    )


class PayableInvoice(Base):
    """Supporting metadata; amounts and settlements always come from ledger lines."""

    __tablename__ = "payable_invoices"
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    number: Mapped[str] = mapped_column(sa.String(250))
    supplier_name: Mapped[str] = mapped_column(sa.String(250))
    currency: Mapped[str] = mapped_column(sa.String(3))
    due_date: Mapped[date] = mapped_column(sa.Date)
    created_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="invoice_currency"),
        sa.CheckConstraint("length(trim(number)) > 0", name="invoice_number"),
        sa.CheckConstraint("length(trim(supplier_name)) > 0", name="invoice_supplier"),
    )


class InvoiceLedgerLink(Base):
    """Matches invoice recognition/payment lines without modifying posted entries."""

    __tablename__ = "invoice_ledger_links"
    line_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("journal_lines.id", ondelete="RESTRICT"), primary_key=True
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("payable_invoices.id", ondelete="RESTRICT"), index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
