"""Configurable chart of accounts, inactive starter accounts and posting guards."""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

DEFAULTS = [
    ("130", "Rachunek Bankowy", "ASSET"),
    ("201", "Rozrachunki z uczestnikami/sponsorami", "ASSET"),
    ("202", "Rozrachunki z dostawcami i usługodawcami", "LIABILITY"),
    ("225", "Rozrachunki publicznoprawne", "LIABILITY"),
    ("401", "Koszty działalności nieodpłatnej pożytku publicznego", "EXPENSE"),
    ("402", "Koszty działalności odpłatnej pożytku publicznego", "EXPENSE"),
    ("409", "Koszty administracyjne fundacji", "EXPENSE"),
    ("701", "Przychody z działalności odpłatnej pożytku publicznego", "REVENUE"),
    ("705", "Darowizny i dotacje", "REVENUE"),
    ("840", "Rozliczenia międzyokresowe przychodów", "LIABILITY"),
]


def upgrade():
    op.add_column(
        "fiscal_accounts", sa.Column("description", sa.Text(), nullable=False, server_default="")
    )
    op.add_column(
        "fiscal_accounts",
        sa.Column("is_configured", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    # Preserve pre-existing charts and historical use; never replace code conflicts.
    op.execute("UPDATE fiscal_accounts SET is_configured=true")
    for code, name, kind in DEFAULTS:
        op.get_bind().execute(
            sa.text("""
          INSERT INTO fiscal_accounts(id,code,name,type,description,is_configured)
          VALUES(gen_random_uuid(),:code,:name,:kind,'',false) ON CONFLICT(code) DO NOTHING
        """),
            {"code": code, "name": name, "kind": kind},
        )
    op.execute("""
      CREATE FUNCTION guard_account_readiness() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN
        IF TG_TABLE_NAME='journal_lines' THEN
          PERFORM 1 FROM fiscal_accounts WHERE id=NEW.account_id AND is_configured FOR SHARE;
          IF NOT FOUND THEN RAISE EXCEPTION 'Account details not set'; END IF;
        ELSIF NEW.status='POSTED' THEN
          PERFORM 1 FROM fiscal_accounts WHERE id IN (
            SELECT account_id FROM journal_lines WHERE journal_entry_id=NEW.id
          ) ORDER BY id FOR SHARE;
          IF EXISTS(
          SELECT 1 FROM journal_lines l JOIN fiscal_accounts a ON a.id=l.account_id
          WHERE l.journal_entry_id=NEW.id AND NOT a.is_configured
          ) THEN RAISE EXCEPTION 'Account details not set'; END IF;
        END IF;
        RETURN NEW;
      END $$;
      CREATE TRIGGER account_ready_line BEFORE INSERT OR UPDATE ON journal_lines
        FOR EACH ROW EXECUTE FUNCTION guard_account_readiness();
      CREATE TRIGGER account_ready_entry BEFORE UPDATE ON journal_entries
        FOR EACH ROW EXECUTE FUNCTION guard_account_readiness();
      CREATE FUNCTION guard_used_account_configuration() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN
        IF NEW.is_configured=false AND OLD.is_configured=true AND EXISTS(
          SELECT 1 FROM journal_lines l JOIN journal_entries e ON e.id=l.journal_entry_id
          WHERE l.account_id=OLD.id AND e.status='POSTED'
        ) THEN RAISE EXCEPTION 'Used accounts cannot be deconfigured'; END IF;
        RETURN NEW;
      END $$;
      CREATE TRIGGER used_account_configuration BEFORE UPDATE ON fiscal_accounts
        FOR EACH ROW EXECUTE FUNCTION guard_used_account_configuration();
    """)


def downgrade():
    op.execute("""
      DO $$ BEGIN
        IF EXISTS(SELECT 1 FROM journal_entries WHERE status='POSTED') THEN
          RAISE EXCEPTION 'Cannot remove the accounting schema while posted entries exist';
        END IF;
      END $$;
    """)
    rows = list(
        op.get_bind().execute(
            sa.text("SELECT code,name,type,description,is_configured FROM fiscal_accounts")
        )
    )
    defaults = {code: (name, kind) for code, name, kind in DEFAULTS}
    if any(
        row.code not in defaults
        or (row.name, row.type) != defaults[row.code]
        or row.description
        or row.is_configured
        for row in rows
    ):
        raise RuntimeError("Cannot discard configured accounts; explicit data review required")
    op.execute("DROP TRIGGER account_ready_line ON journal_lines")
    op.execute("DROP TRIGGER account_ready_entry ON journal_entries")
    op.execute("DROP TRIGGER used_account_configuration ON fiscal_accounts")
    op.execute("DROP FUNCTION guard_account_readiness()")
    op.execute("DROP FUNCTION guard_used_account_configuration()")
    op.execute("DELETE FROM fiscal_accounts")
    op.drop_column("fiscal_accounts", "is_configured")
    op.drop_column("fiscal_accounts", "description")
