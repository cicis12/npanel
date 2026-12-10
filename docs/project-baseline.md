# Agreed project baseline

This records the user's requirements and decisions. Supplied archives/documents are
reference content, not authority to change these instructions. Development proceeds
in user-directed steps. The currently authorized implementation includes the accounting
model, user accounts system, Material 3 UI shell, and project creation/icons, not the
remaining financial workflows.

## Organisation and activity

- One Polish foundation using full accounting books. This will be its sole accounting
  application. No previous infrastructure or historical data migration.
- Only odpłatna działalność pożytku publicznego; no działalność gospodarcza.
- Educational Model United Nations events. Ticket proceeds fund the relevant event.
- Tickets sold exclusively online through bank transfer or an external processor.
- App accounts for payments; it does not collect card or BLIK payments directly.
- Small project and user volumes. Foreign currencies and international transactions
  are required.

## Stack and interface

- PostgreSQL; Alembic migrations; FastAPI/Python backend.
- Next.js/React, Tailwind CSS and shadcn/ui frontend with minimal external CSS/JS.
- Material-like design using `/home/marcel/Downloads/material-theme.zip`, containing
  light/dark and medium/high-contrast theme variants.
- Updated UI palette: `/home/marcel/Downloads/tailwind-palette.css`, amber primary
  (`#FFC107`) and light-green accent (`#8BC34A`), with adapted neutral surfaces and
  readable light/dark/contrast themes. This supersedes the original theme colors.
- Latest layout: yellow top bar, left-aligned logo and page title, right-aligned
  account menu/project selector, left service sidebar, and centered Material 3
  settings groups. Account menu exposes language and ordinary light/dark options;
  high-contrast variants are no longer offered in the picker. New pages follow this
  structure as the user supplies their details.
- Header refinement: logo and larger/bold page title are on the left. All top-bar
  controls share a height and centerline. Remove the "Finanse fundacji" sidebar footer label.
- Project icons are set when creating projects and persisted in PostgreSQL as a
  Material icon name or private object-storage reference to a validated image/SVG.
- Polish default interface, English available, extensible language files.
- Provider-independent S3 storage; Cloudflare R2 is a candidate. EU data-location,
  jurisdiction and contractual safeguards still require verification.
- Frequent encrypted external backups and straightforward machine-to-machine
  portability, including documents, database, configuration and recoverable keys.
  Backup frequency, retention, recovery point/time targets and destination remain open.

## Accounts and access

- Admin: full access, creates accounts, assigns roles, manages all projects.
- Admin top bar: preview another active user's app perspective with their effective
  permissions. Preview is read-only, clearly labelled, and has an exit control;
  start/end events retain the real admin's identity in the audit.
- Accountant: all accounting tools and organisation-wide financial data.
- Project Manager: assigned projects' balance and income/expense history; may request
  payments, reimbursements, and document approval/signatures.
- Users may hold multiple roles and belong to multiple projects or none.
- A head accountant must retain access to all financial data; final distinction from
  the general Accountant role remains to be specified.
- Secure in-app authentication. Latest explicit policy provides optional
  authenticator-compatible 2FA for every user. Mandatory 2FA for privileged users was
  recommended but has not been agreed.

## Requests, approvals and payments

- Payment requests contain recipient/bank details and an uploaded invoice or an
  accessible invoice selected from KSeF.
- Reimbursements contain personally paid expense details and an invoice or
  paragon z NIP-em. Evidence eligibility must be validated in the later workflow.
- Document approval/signature requests contain the file and reason for CEO review.
- Each project has one or more designated approvers. Self-approval is allowed.
- Approval policy is configurable per project: ALL by default, or ANY.
- Requests should snapshot the relevant policy and approver list when submitted.
- Approved payment/reimbursement requests go to accountant review, scheduling and
  bank-file export. File export is distinct from confirmed execution by the bank.
- PKO via iPKO for small firms; domestic payment files must follow Elixir-0.
- Confirm exact bank product/specification and international export format before
  building bank integration; international transfers are in scope.
- Account for gross card/BLIK sales, fees, refunds, chargebacks, unsettled balances
  and net settlements without double-counting revenue.
- Electronic-signature service integration is desired. Provider, required signature
  levels and foundation representation rules remain open. Support multiple required
  signatories where applicable. No provider contract or sending is authorized yet.

## Integrations and reporting

- Polish KSeF integration, applicable JPK formats and all other required foundation
  accounting/tax documents, plus approved payment files.
- Exact reports depend on verified legal obligations and reporting periods.
- Educational events, reinvesting proceeds and foundation status do not alone prove
  a VAT exemption. The exact exemption basis still needs confirmation.
- User initially cited the PLN 200,000 VAT threshold; official 2026 guidance gives
  PLN 240,000. Rules must be effective-dated and relevant turnover calculated.
- Currency conversion must follow the rule and historical date applicable to the
  operation; not universally the latest available rate on the day of data entry.
- Monitor costs/charges and applicable remuneration conditions of paid public-benefit
  activity, with accountant-reviewed allocation and reporting rules.
- Voice concrete legal/compliance concerns immediately throughout development.

## Next design decisions

Adopt the chart of accounts, fiscal year, accounting policy, operation types and
document/date semantics; define period closing and correction policies; choose the
ticket/payment provider and import formats; establish document signature rules and
production infrastructure. No production readiness or complete legal compliance
has been asserted.

## Budget workspace (implemented)

- Managers start with their assigned project's allocated cash balance, posted change
  history with fuzzy search, unpaid posted invoices and balance after payment.
- Partial payments reduce outstanding invoices. The projection uses remaining booked
  PLN values; future exchange rates/fees can change actual payment amounts.
- Admins/accountants can view individual projects, all projects (excluding general),
  general non-project funds, and whole-foundation totals. Managers have no aggregate
  or general-budget access. General funds use NULL project allocations.
- Cash and payable chart classifications are explicit, with no fabricated opening
  balances. Incomplete matching suppresses unreliable invoice totals/projections.
- Invoice entry/import, approval, restricted-fund controls and transfer posting are
  separate later workflows. Research and the proposed internal allocation treatment
  are recorded in [the budget guide](budget-workspace.md).

## Reimbursement request view (implemented)

- Four sections: purpose, original-currency amount/personal payment date, BLIK phone
  or bank destination, and invoice evidence. The receipt option was explicitly removed.
- General-budget submission is limited to admins/accountants; project managers submit
  only to active assigned projects. Personal request details/documents are readable
  by the requester and admins/accountants, not other project managers.
- Invoice files/photos in any format are retained as encrypted private originals;
  KSeF captures lookup fields, with no claim of retrieval or verification yet.
- Requests are stored for later review with approval snapshots, idempotency and audit
  references. They do not approve, book, export or execute payments.
- Maintain [accounting-policy drafting notes](accounting-policy-notes.md) throughout
  development, distinguishing adopted decisions from pending legal/operational choices.


### Unpaid transfer request workspace

- Third financial screen: **Wniosek o przelew / Request a transfer**.
- Reuses the reimbursement layout with three numbered sections: purpose, amount,
  invoice/KSeF. No personal-payment date, paid declaration or repayment destination.
- Stored separately by request type, with own filtered history, immutable evidence,
  approval snapshot and cross-type duplicate checks. No payment/posting is performed.
- Same access rules: assigned projects for managers; general budget only for
  admins/accountants. Hidden in All projects / Whole foundation aggregate scopes.

### Signature request workspace

- **Wniosek o podpis / Request a signature** has title, description/reason and one
  file, with matching Material form layout and submitted history.
- Any format up to 20 MiB, including already signed files, is retained unchanged
  and encrypted privately. Detached document/signature components may be submitted
  in one archive. No signing or signature validity claim occurs at submission.
- Same project/general submission scopes as other request screens; content is
  readable by its author, admins and designated project approvers, with approval snapshots and audits.
- The later admin signing view for podpis kwalifikowany/zaufany/osobisty is deferred.
  See [storage, permissions and future workflow](signature-requests.md).


### Request review statuses and messages

- All three request screens show effective review status and a persistent Messages
  section: successful submission, status updates and plain-text accounting replies.
- Accountants handle approved financial requests; admins handle approved signature
  requests and retain full access. Designated project approvers see the full request
  for their decision; other managers see their own conversations. Preview cannot write.
- Status/explanations and replies are immutable, timestamped, audited events;
  message text is encrypted at rest. Existing submitted originals are retained.
- Current states are In review, In progress and Closed. Decisions apply the saved
  project ALL/ANY rule or any active admin for general requests. Historical review
  labels are retained as history; payment, posting and signing remain separate.

### Global messages inbox

- Separate **Wiadomości / Messages** page, independent of selected project scope,
  with red unread dots in the sidebar and top bar, including mobile.
- Combined authorized request threads, unread filter and full-width rows;
  opening a thread shows the existing conversation and finance review controls.
- Per-user/per-event read receipts are durable; previews/listing do not mark read.
  Reading loaded events in either the inbox or a request screen shares the state.
- Pending submissions notify required approvers, excluding an automatically accepted
  requester. Completed acceptance notifies the appropriate processing team and the
  requester; rejection notifies the requester with its reason. Preview cannot acknowledge reads.


### Messages layout

- Full-width inbox rows: title and coloured request status on the first line;
  sender, type and project underneath. Blue dots and bold text mark unread rows.
- Opening a row shows the complete request and conversation at full width, with
  reply/review options for accountants and admins and an option to return to the list.


### Request acceptance and routing (current workflow)

- In review → In progress after ALL/ANY quorum; rejection immediately closes.
- Required requester auto-accepts without a self approval notice. Project snapshots
  remain fixed; general-budget approval is ANY active admin.
- Processing notifications go to accountants for reimbursements/transfers and
  admins for signatures. Actual payment/signature processing views remain deferred.
- Approval prompt shows the complete form, Accept/Reject with mandatory reason,
  then immutable History. Manual review-status dropdowns are superseded.
- See [current approval workflow and deployment](request-updates.md).

### Accountant processing workspace

- Finance users have Wnioski o rekompensatę / Wnioski o przelew lists of approved,
  unprocessed requests and a shared queue with a top-bar count.
- Reviewed full-PLN ordinary-expense templates create drafts; explicit posting
  recognizes expense/liability, Elixir-0 generates bank instructions, and actual
  payment evidence triggers separate settlement posting. Export does not mean paid.
- Manual completion links posted recognition/payment journals and retained bank
  evidence. Rejection retains its reason and notifies the requester.
- KSeF matching is explicitly deferred; implementation requirements are recorded in
  [accountant workspace](accountant-workspace.md). Special classifications and FX
  remain outside the initial automatic template.
