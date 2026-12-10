-- This file is part of revision 0001. Do not edit after deploying that revision.
CREATE FUNCTION guard_journal_entry() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    line_count bigint;
    debit_total numeric;
    credit_total numeric;
    next_position bigint;
    next_number bigint;
    prefix text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'DRAFT' OR NEW.entry_num IS NOT NULL
           OR NEW.journal_position IS NOT NULL OR NEW.posted_at IS NOT NULL
           OR NEW.posted_by IS NOT NULL THEN
            RAISE EXCEPTION 'New journal entries must be unnumbered drafts';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.status = 'POSTED' THEN
        RAISE EXCEPTION 'Posted journal entries are immutable; record a correction instead';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;

    IF NEW.status = 'POSTED' THEN
        IF NEW.entry_num IS NOT NULL OR NEW.journal_position IS NOT NULL
           OR NEW.posted_at IS NOT NULL THEN
            RAISE EXCEPTION 'Posting numbers and timestamps are assigned by the database';
        END IF;
        IF NEW.posted_by IS NULL THEN
            RAISE EXCEPTION 'Posting requires an identified user';
        END IF;

        -- Freeze account definitions against concurrent redefinition during posting.
        PERFORM 1 FROM fiscal_accounts
         WHERE id IN (SELECT account_id FROM journal_lines WHERE journal_entry_id = NEW.id)
         ORDER BY id FOR SHARE;

        -- Line writes lock the same entry row, serializing them with this transition.
        SELECT count(*),
               coalesce(sum(amount) FILTER (WHERE side = 'DEBIT'), 0),
               coalesce(sum(amount) FILTER (WHERE side = 'CREDIT'), 0)
          INTO line_count, debit_total, credit_total
          FROM journal_lines WHERE journal_entry_id = NEW.id;
        IF line_count < 2 OR debit_total <= 0 OR debit_total <> credit_total THEN
            RAISE EXCEPTION 'Posting requires at least two lines and equal nonzero PLN debit/credit totals';
        END IF;
        IF EXISTS (
            SELECT 1 FROM journal_lines WHERE journal_entry_id = NEW.id AND (
                (rate_source = 'NBP' AND rate_date >= NEW.operation_date) OR
                (rate_source IN ('ACTUAL', 'PLN') AND rate_date <> NEW.operation_date)
            )
        ) THEN
            RAISE EXCEPTION 'Exchange-rate date does not match the transaction rule';
        END IF;

        -- Unlike PostgreSQL sequences, these allocations roll back with the posting.
        -- The global counter also serializes allocation across different monthly prefixes.
        INSERT INTO journal_counters(key, value) VALUES ('journal_position', 1)
        ON CONFLICT (key) DO UPDATE SET value = journal_counters.value + 1
        RETURNING value INTO next_position;

        prefix := NEW.entry_type || '/' || to_char(NEW.accounting_date, 'YYYY/MM');
        INSERT INTO journal_counters(key, value) VALUES (prefix, 1)
        ON CONFLICT (key) DO UPDATE SET value = journal_counters.value + 1
        RETURNING value INTO next_number;

        NEW.entry_num := prefix || '/' || next_number::text;
        NEW.journal_position := next_position;
        NEW.posted_at := clock_timestamp();
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER journal_entry_guard
BEFORE INSERT OR UPDATE OR DELETE ON journal_entries
FOR EACH ROW EXECUTE FUNCTION guard_journal_entry();

CREATE FUNCTION guard_journal_line() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    parent_id uuid;
    parent_status text;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.journal_entry_id <> OLD.journal_entry_id THEN
        RAISE EXCEPTION 'Moving journal lines between entries is forbidden; recreate the draft line';
    END IF;
    IF TG_OP = 'DELETE' THEN
        parent_id := OLD.journal_entry_id;
    ELSE
        parent_id := NEW.journal_entry_id;
    END IF;
    SELECT status INTO parent_status FROM journal_entries WHERE id = parent_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Journal entry does not exist';
    END IF;
    IF parent_status = 'POSTED' THEN
        RAISE EXCEPTION 'Lines of posted journal entries are immutable';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER journal_line_guard
BEFORE INSERT OR UPDATE OR DELETE ON journal_lines
FOR EACH ROW EXECUTE FUNCTION guard_journal_line();

CREATE FUNCTION guard_posted_account() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.code, NEW.name, NEW.type) IS DISTINCT FROM ROW(OLD.code, OLD.name, OLD.type)
       AND EXISTS (
           SELECT 1 FROM journal_lines l JOIN journal_entries e ON e.id = l.journal_entry_id
           WHERE l.account_id = OLD.id AND e.status = 'POSTED'
       ) THEN
        RAISE EXCEPTION 'Accounts used by posted entries cannot be redefined';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER posted_account_guard BEFORE UPDATE ON fiscal_accounts
FOR EACH ROW EXECUTE FUNCTION guard_posted_account();

CREATE FUNCTION prevent_ledger_truncate() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Truncating ledger tables is forbidden';
END;
$$;

CREATE TRIGGER journal_entries_no_truncate BEFORE TRUNCATE ON journal_entries
EXECUTE FUNCTION prevent_ledger_truncate();
CREATE TRIGGER journal_lines_no_truncate BEFORE TRUNCATE ON journal_lines
EXECUTE FUNCTION prevent_ledger_truncate();

CREATE FUNCTION ensure_project_approvers() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    project_ids uuid[];
    project_id_to_check uuid;
BEGIN
    IF TG_TABLE_NAME = 'projects' THEN
        project_ids := ARRAY[NEW.id];
    ELSIF TG_OP = 'DELETE' THEN
        project_ids := ARRAY[OLD.project_id];
    ELSIF TG_OP = 'UPDATE' THEN
        project_ids := ARRAY[OLD.project_id, NEW.project_id];
    ELSE
        project_ids := ARRAY[NEW.project_id];
    END IF;
    FOREACH project_id_to_check IN ARRAY project_ids LOOP
        -- Serializes concurrent removal of different approvers of the same project.
        PERFORM 1 FROM projects WHERE id = project_id_to_check FOR UPDATE;
        IF FOUND AND NOT EXISTS (
            SELECT 1 FROM project_approvers WHERE project_id = project_id_to_check
        ) THEN
            RAISE EXCEPTION 'Every project must have at least one approver';
        END IF;
    END LOOP;
    RETURN NULL;
END;
$$;

-- Memberships can be inserted after the project within the same transaction.
CREATE CONSTRAINT TRIGGER project_requires_approvers
AFTER INSERT OR UPDATE ON projects DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION ensure_project_approvers();
CREATE CONSTRAINT TRIGGER approver_membership_required
AFTER INSERT OR UPDATE OR DELETE ON project_approvers DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION ensure_project_approvers();
