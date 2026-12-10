-- Apply as the database owner after migrations, to a separately created LOGIN role:
-- psql "$MIGRATION_DATABASE_URL" --set=runtime_role=npanel_app -f deployment/runtime-grants.sql
-- The runtime role must NOT own tables/schema or inherit owner/superuser privileges.
-- These are the current account API's grants; future ledger APIs need a separate review.
GRANT USAGE ON SCHEMA public TO :"runtime_role";
GRANT SELECT, INSERT, UPDATE ON users TO :"runtime_role";
GRANT SELECT, INSERT ON projects TO :"runtime_role";
GRANT SELECT, INSERT, DELETE ON project_approvers TO :"runtime_role";
-- Project editing never permits changing creator/timestamp or deleting projects.
GRANT UPDATE (code, name, start_date, end_date, status, activity_type, main_admin_id, approval_policy,
              icon_name, icon_object_key, icon_content_type) ON projects TO :"runtime_role";
GRANT SELECT, INSERT, UPDATE, DELETE
    ON user_roles, project_memberships, auth_sessions, account_tokens, recovery_codes, auth_throttles
    TO :"runtime_role";
GRANT SELECT, INSERT ON auth_audit TO :"runtime_role";

-- Read-only financial workspace. Posting and invoice-registration APIs are not granted here.
GRANT SELECT ON fiscal_accounts, journal_entries, journal_lines,
    payable_invoices, invoice_ledger_links TO :"runtime_role";
GRANT SELECT, INSERT, UPDATE, DELETE ON budget_accounts TO :"runtime_role";

-- Submitted reimbursement originals and approval snapshots are append-only.
GRANT SELECT, INSERT ON reimbursement_requests, reimbursement_approvers TO :"runtime_role";

-- Signature request originals and approver snapshots are append-only.
GRANT SELECT, INSERT ON signature_requests, signature_approvers TO :"runtime_role";

-- Replies and review status events are retained without rewriting originals.
GRANT SELECT, INSERT ON request_updates TO :"runtime_role";
GRANT USAGE, SELECT ON SEQUENCE request_updates_sequence_seq TO :"runtime_role";

-- Per-user inbox receipts; never rewrite request messages.
GRANT SELECT, INSERT ON request_reads TO :"runtime_role";

-- Approval snapshots, decisions and routing notices are append-only.
GRANT SELECT, INSERT ON request_workflows, workflow_approvers, approval_decisions, request_deliveries TO :"runtime_role";
GRANT EXECUTE ON FUNCTION request_workflow_phase(uuid) TO :"runtime_role";

-- Reviewed accountant plans and completion evidence; originals remain append-only.
GRANT SELECT, INSERT ON accounting_queue, payment_exports, payment_export_items,
    request_resolutions TO :"runtime_role";
GRANT SELECT ON accounting_period_locks TO :"runtime_role";
GRANT EXECUTE ON FUNCTION request_approval_phase(uuid) TO :"runtime_role";
GRANT SELECT, INSERT ON journal_entries, journal_lines, payable_invoices, invoice_ledger_links TO :"runtime_role";
GRANT UPDATE (status, posted_by) ON journal_entries TO :"runtime_role";
-- Posting triggers allocate transactional sequence counters.
GRANT SELECT, INSERT, UPDATE ON journal_counters TO :"runtime_role";
GRANT SELECT, INSERT ON bank_evidence TO :"runtime_role";
-- PostgreSQL requires an UPDATE column privilege for the posting trigger's FOR SHARE.
-- An identity trigger rejects writes to this column; no chart definitions are editable.
GRANT UPDATE (id) ON fiscal_accounts TO :"runtime_role";
GRANT INSERT ON fiscal_accounts TO :"runtime_role";

-- Editable account definitions; posted code/name/type remain protected by ledger triggers.
GRANT UPDATE (code,name,type,description,is_configured) ON fiscal_accounts TO :"runtime_role";
