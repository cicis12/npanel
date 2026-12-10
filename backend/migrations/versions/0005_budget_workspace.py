"""Budget report classifications and invoice/settlement matching metadata."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "budget_accounts",
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("fiscal_accounts.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.CheckConstraint("kind IN ('CASH', 'PAYABLE')", name="budget_account_kind"),
    )
    op.create_table(
        "payable_invoices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("number", sa.String(250), nullable=False),
        sa.Column("supplier_name", sa.String(250), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="invoice_currency"),
        sa.CheckConstraint("length(trim(number)) > 0", name="invoice_number"),
        sa.CheckConstraint("length(trim(supplier_name)) > 0", name="invoice_supplier"),
    )
    op.create_table(
        "invoice_ledger_links",
        sa.Column(
            "line_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("journal_lines.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "invoice_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("payable_invoices.id", ondelete="RESTRICT"),
            nullable=False,
        ),
    )
    op.add_column(
        "invoice_ledger_links",
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
    )
    op.add_column(
        "invoice_ledger_links",
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_invoice_ledger_links_invoice_id", "invoice_ledger_links", ["invoice_id"])
    op.execute("""
    CREATE FUNCTION check_budget_account_kind() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM fiscal_accounts a WHERE a.id = NEW.account_id
          AND ((NEW.kind = 'CASH' AND a.type = 'ASSET')
            OR (NEW.kind = 'PAYABLE' AND a.type = 'LIABILITY'))) THEN
            RAISE EXCEPTION 'Budget account classification must match the account type';
        END IF;
        RETURN NEW;
    END;
    $$;
    CREATE TRIGGER budget_account_kind_guard BEFORE INSERT OR UPDATE ON budget_accounts
    FOR EACH ROW EXECUTE FUNCTION check_budget_account_kind();
    CREATE FUNCTION check_invoice_link() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM journal_lines l
                       JOIN payable_invoices i ON i.id = NEW.invoice_id
                       WHERE l.id = NEW.line_id AND l.currency = i.currency) THEN
            RAISE EXCEPTION 'Invoice and settlement currencies must match';
        END IF;
        RETURN NEW;
    END;
    $$;
    CREATE TRIGGER invoice_link_currency_guard BEFORE INSERT OR UPDATE ON invoice_ledger_links
    FOR EACH ROW EXECUTE FUNCTION check_invoice_link();
    CREATE FUNCTION check_linked_line_currency() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF EXISTS (SELECT 1 FROM invoice_ledger_links x
                   JOIN payable_invoices i ON i.id = x.invoice_id
                   WHERE x.line_id = NEW.id AND i.currency <> NEW.currency) THEN
            RAISE EXCEPTION 'Invoice and settlement currencies must match';
        END IF;
        RETURN NEW;
    END;
    $$;
    CREATE TRIGGER linked_line_currency_guard BEFORE UPDATE OF currency ON journal_lines
    FOR EACH ROW EXECUTE FUNCTION check_linked_line_currency();
    CREATE FUNCTION check_classified_account_type() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF EXISTS (SELECT 1 FROM budget_accounts b WHERE b.account_id = NEW.id
                   AND ((b.kind = 'CASH' AND NEW.type <> 'ASSET')
                   OR (b.kind = 'PAYABLE' AND NEW.type <> 'LIABILITY'))) THEN
            RAISE EXCEPTION 'Budget account classification must match the account type';
        END IF;
        RETURN NEW;
    END;
    $$;
    CREATE TRIGGER classified_account_type_guard BEFORE UPDATE OF type ON fiscal_accounts
    FOR EACH ROW EXECUTE FUNCTION check_classified_account_type();
    CREATE FUNCTION guard_linked_invoice() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF EXISTS (SELECT 1 FROM invoice_ledger_links WHERE invoice_id = OLD.id) THEN
            RAISE EXCEPTION 'Linked invoice metadata cannot be rewritten';
        END IF;
        RETURN NEW;
    END;
    $$;
    CREATE TRIGGER linked_invoice_guard BEFORE UPDATE ON payable_invoices
    FOR EACH ROW EXECUTE FUNCTION guard_linked_invoice();
    """)


def downgrade():
    op.execute("DROP TRIGGER linked_line_currency_guard ON journal_lines")
    op.execute("DROP FUNCTION check_linked_line_currency()")
    op.execute("DROP TRIGGER classified_account_type_guard ON fiscal_accounts")
    op.execute("DROP FUNCTION check_classified_account_type()")
    op.drop_table("invoice_ledger_links")
    op.drop_table("payable_invoices")
    op.drop_table("budget_accounts")
    op.execute("DROP FUNCTION guard_linked_invoice()")
    op.execute("DROP FUNCTION check_invoice_link()")
    op.execute("DROP FUNCTION check_budget_account_kind()")
