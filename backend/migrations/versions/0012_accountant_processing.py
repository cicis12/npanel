# ruff: noqa: E501
"""Accountant queue, retained bank exports and completion evidence."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def fk(name, target, **kw):
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(target, ondelete="RESTRICT"), **kw)


def stamp():
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


CONTENT = """
(kind = 'MESSAGE' AND status IS NULL AND body_encrypted IS NOT NULL AND decision_id IS NULL) OR
(kind = 'STATUS' AND status IS NOT NULL AND status IN
 ('IN_REVIEW','NEEDS_INFORMATION','READY_FOR_APPROVAL','REJECTED','IN_PROGRESS','CLOSED','COMPLETED') AND decision_id IS NULL) OR
(kind = 'WORKFLOW' AND status IS NOT NULL AND status IN ('IN_REVIEW','CLOSED') AND decision_id IS NULL) OR
(kind = 'DECISION' AND decision_id IS NOT NULL AND status IS NOT NULL AND status IN ('IN_REVIEW','IN_PROGRESS','CLOSED')) OR
(kind = 'ROUTED' AND status IS NOT NULL AND status = 'IN_PROGRESS' AND decision_id IS NULL)
"""


APPROVAL_PHASE = """
CREATE FUNCTION request_workflow_phase(wid uuid) RETURNS text LANGUAGE sql STABLE AS $$
      SELECT CASE
        WHEN w.legacy_rejection_id IS NOT NULL OR EXISTS (
          SELECT 1 FROM approval_decisions d WHERE d.workflow_id=w.id AND d.decision='REJECT'
        ) THEN 'CLOSED'
        WHEN (SELECT count(*) FROM workflow_approvers a WHERE a.workflow_id=w.id)>0 AND (
          (w.approval_policy='ANY' AND EXISTS (SELECT 1 FROM approval_decisions d WHERE d.workflow_id=w.id AND d.decision='ACCEPT')) OR
          (w.approval_policy='ALL' AND
            (SELECT count(*) FROM approval_decisions d WHERE d.workflow_id=w.id AND d.decision='ACCEPT') =
            (SELECT count(*) FROM workflow_approvers a WHERE a.workflow_id=w.id))
        ) THEN 'IN_PROGRESS' ELSE 'IN_REVIEW' END FROM request_workflows w WHERE w.id=wid;
    $$;
"""


def upgrade():
    op.drop_constraint("request_update_content", "request_updates", type_="check")
    op.create_check_constraint("request_update_content", "request_updates", CONTENT)
    op.create_table(
        "bank_evidence",
        sa.Column("id", sa.Uuid(), primary_key=True),
        fk("request_id", "reimbursement_requests.id", nullable=False),
        sa.Column("object_key", sa.String(100), nullable=False, unique=True),
        sa.Column("file_name", sa.String(250), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        fk("created_by", "users.id", nullable=False),
        stamp(),
        sa.UniqueConstraint("request_id", "sha256"),
        sa.CheckConstraint("size>0 AND size<=20971520", name="bank_evidence_size"),
    )
    op.create_table(
        "accounting_queue",
        sa.Column("id", sa.Uuid(), primary_key=True),
        fk("request_id", "reimbursement_requests.id", nullable=False, unique=True),
        sa.Column("document_key", sa.String(64), nullable=False, unique=True),
        fk("entry_id", "journal_entries.id", nullable=False, unique=True),
        fk("invoice_id", "payable_invoices.id", nullable=False, unique=True),
        fk("liability_account_id", "fiscal_accounts.id", nullable=False),
        fk("bank_account_id", "fiscal_accounts.id", nullable=False),
        sa.Column("payment_encrypted", sa.Text(), nullable=False),
        fk("created_by", "users.id", nullable=False),
        stamp(),
    )
    op.create_table(
        "payment_exports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("client_token", sa.Uuid(), nullable=False, unique=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("content_encrypted", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        fk("created_by", "users.id", nullable=False),
        stamp(),
    )
    op.create_table(
        "payment_export_items",
        fk("queue_id", "accounting_queue.id", primary_key=True),
        fk("export_id", "payment_exports.id", nullable=False),
    )
    op.create_index("ix_payment_export_items_export_id", "payment_export_items", ["export_id"])
    op.create_table(
        "request_resolutions",
        fk("request_id", "reimbursement_requests.id", primary_key=True),
        sa.Column("outcome", sa.String(12), nullable=False),
        fk("recognition_entry_id", "journal_entries.id"),
        fk("payment_entry_id", "journal_entries.id", unique=True),
        sa.Column("evidence_encrypted", sa.Text(), nullable=False),
        fk("created_by", "users.id", nullable=False),
        stamp(),
        sa.CheckConstraint("outcome IN ('REJECTED','MANUAL','SETTLED')", name="resolution_outcome"),
        sa.CheckConstraint(
            "outcome='REJECTED' OR (recognition_entry_id IS NOT NULL AND payment_entry_id IS NOT NULL)",
            name="resolution_entries",
        ),
    )
    op.create_table(
        "accounting_period_locks",
        sa.Column("month", sa.Date(), primary_key=True),
        fk("created_by", "users.id", nullable=False),
        stamp(),
        sa.CheckConstraint("extract(day FROM month)=1", name="locked_month_start"),
    )
    for table in (
        "bank_evidence",
        "accounting_queue",
        "payment_exports",
        "payment_export_items",
        "request_resolutions",
        "accounting_period_locks",
    ):
        op.execute(
            f"CREATE TRIGGER {table}_retained BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION guard_approval_original()"
        )
    op.execute(APPROVAL_PHASE.replace("request_workflow_phase", "request_approval_phase"))
    op.execute("""
        CREATE OR REPLACE FUNCTION request_workflow_phase(wid uuid) RETURNS text LANGUAGE sql STABLE AS $$
          SELECT CASE WHEN r.outcome='REJECTED' THEN 'CLOSED'
            WHEN r.outcome IN ('MANUAL','SETTLED') THEN 'COMPLETED'
            ELSE request_approval_phase(wid) END
          FROM request_workflows w LEFT JOIN request_resolutions r ON r.request_id=w.reimbursement_id
          WHERE w.id=wid;
        $$;
    """)
    op.execute(
        "CREATE TRIGGER fiscal_account_identity BEFORE UPDATE OF id ON fiscal_accounts "
        "FOR EACH ROW EXECUTE FUNCTION guard_approval_original()"
    )
    # The ledger itself, including any future posting API, must respect closed months.
    op.execute("""
      CREATE FUNCTION guard_closed_accounting_period() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN
        IF NEW.status='POSTED' AND EXISTS (SELECT 1 FROM accounting_period_locks
          WHERE month=date_trunc('month',NEW.accounting_date)::date) THEN
          RAISE EXCEPTION 'Accounting period is closed';
        END IF;
        RETURN NEW;
      END $$;
      CREATE TRIGGER closed_accounting_period BEFORE INSERT OR UPDATE ON journal_entries
        FOR EACH ROW EXECUTE FUNCTION guard_closed_accounting_period();
    """)


def downgrade():
    connection = op.get_bind()
    if connection.scalar(
        sa.text(
            "SELECT EXISTS(SELECT 1 FROM accounting_queue) OR EXISTS(SELECT 1 FROM request_resolutions) OR EXISTS(SELECT 1 FROM accounting_period_locks) OR EXISTS(SELECT 1 FROM bank_evidence) OR EXISTS(SELECT 1 FROM payment_exports)"
        )
    ):
        raise RuntimeError("Cannot discard retained accountant processing records")
    op.execute("DROP TRIGGER fiscal_account_identity ON fiscal_accounts")
    op.execute("DROP TRIGGER closed_accounting_period ON journal_entries")
    op.execute("DROP FUNCTION guard_closed_accounting_period()")
    op.execute(APPROVAL_PHASE.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION"))
    op.execute("DROP FUNCTION request_approval_phase(uuid)")
    for table in (
        "accounting_period_locks",
        "request_resolutions",
        "payment_export_items",
        "payment_exports",
        "accounting_queue",
        "bank_evidence",
    ):
        op.drop_table(table)
