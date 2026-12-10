# Reimbursement and transfer requests

The four numbered form sections collect purpose, claimed amount/payment date,
reimbursement destination, and invoice evidence. This is a request to return an
expense already paid personally. It is not a payment order, an accounting posting,
a confirmed liability. A designated requester automatically records their own
acceptance under the project's approval policy.

## Access and workflow

- Project managers submit only to active assigned projects. Admins/accountants may
  submit to any active project and to the general (non-project) budget. Aggregate
  scopes are not valid submission destinations. Request reimbursement navigation is
  hidden when All projects or Whole foundation is selected.
- The requester is taken from the authenticated session. There is no client-supplied
  requester identity. Own requests remain readable; admins/accountants can review
  all requests. Another manager, including one on the same project, cannot read a
  person's request, destination or attachment. Designated approval participants may now read the full snapshotted request and
  original for an explicit approval decision; unrelated project membership grants
  no access.
- Submitted originals are append-only and default to `SUBMITTED`. The project
  ALL/ANY policy and designated approvers are snapshotted. The displayed workflow
  starts In review. General-budget requests require any active admin.
- Submission, detail access and document access create audit records with the
  reimbursement reference ID. Admin preview uses effective-user permissions and
  cannot submit or change requests.
- A client submission UUID and keyed request digest make retries idempotent. Reusing
  that UUID with changed data is rejected. Possible duplicate invoice metadata or
  file checksums are flagged for accountant review; partial claims are not silently
  rejected or treated as approved.

## Amount and destination

Original request and full invoice gross amount/currency are stored separately as
NUMERIC(24,6). Currency codes/minor units are checked against the bundled ISO 4217
snapshot from SIX, included in the backend package. Monetary JSON values are strings;
floating-point money is rejected. Nothing is converted automatically: FX treatment,
carrying value and supporting personal-bank conversion evidence belong to accountant
review and the future posting workflow.

BLIK stores a normalized international phone number (nine-digit Polish input gains
+48) and is limited to PLN requests. It is an instruction for later bank/manual
handling, not an ELIXIR-0 destination or a claim that the configured bank product
supports outgoing phone transfers. No payment is executed.

Bank instructions support IBAN/Polish NRB or non-IBAN international details.
IBAN syntax/mod-97 and Polish length, BIC format and basic international fields are
validated. This is not bank ownership, account reachability, sanction screening or
a complete bank-file validation. Country-specific transfer/export requirements are
for the later bank workflow. Non-IBAN routes require BIC and written routing details.
Full beneficiary/destination instructions are encrypted using the existing persistent
application encryption key. Lists contain only a masked destination; full values are
returned only by authorized detail reads.

## Invoice evidence

The only choices are **invoice file/photo** and **invoice in KSeF**. There is no
receipt submission type. Invoice upload accepts any file format up to 20 MiB and
preserves the original bytes with SHA-256. Originals are application-encrypted before
private storage under `reimbursement-documents/<random UUID>.bin`. They are never
rendered or parsed on the server, served publicly, or embedded into app HTML.

Authorized download decrypts and verifies byte length/checksum, uses an inert
`application/octet-stream` attachment response, restrictive CSP, no-sniff and no-store.
Content type/filename supplied by the browser is not trusted as a safety signal.
The app does not perform malware scanning or guarantee that opening a downloaded
file is safe. Production file-handling procedures must define scanning and safe
review. Both declared Content-Length and streamed body bytes are bounded.

KSeF mode records issue date, seller NIP, seller invoice number, full gross amount,
currency and optional KSeF reference; supplier name helps humans identify the
purchase. These fields are available from the invoice/transaction information and
match official search filters. **No KSeF document has been fetched or verified by
this feature**; every such request is visibly marked for lookup. Actual integration
must retrieve under the foundation's authorized context, verify buyer identity,
amount/currency and duplicates, and preserve the original document before posting.
See the [official application manual](https://ksef.podatki.gov.pl/media/i1ubiukl/aplikacja-podatnika-ksef-20-podrecznik-uzytkownika_25042026.pdf).

The form does not collect the buyer's NIP. The accountant must verify the buyer's
identity against the original invoice or retrieved KSeF document. The optional API
field remains for compatibility with existing stored submissions. Differences between claim and document currency/amount and
possible duplicates remain explicit review flags. Personal payment evidence and
expense eligibility still need accountant verification.

## Deployment and recovery

Apply Alembic through `0011` and reapply `deployment/runtime-grants.sql` to restricted runtime
roles. Migration rollback refuses to remove retained reimbursement submissions.
`./devrun.sh` applies migrations at startup. No example requests or invoices are
inserted in the configured application database.

Storage uses the existing S3-compatible adapter. Extend bucket permissions to private
`reimbursement-documents/*` (Put/Get/Delete for rollback cleanup) in addition to
`project-icons/*`; no public ACL or public/signed URL is created. Local development
uses `ASSET_STORAGE_ROOT`, then the older `ICON_STORAGE_ROOT`, then `.local/assets`.
Encrypted objects need up to 28 MiB for a 20 MiB original. Storage/database failure
rolls the request back and attempts object deletion; failed cleanup is logged for
orphan maintenance.

Move/back up the database, private object prefix and persistent encryption key
coherently. Losing/changing that key makes payout data and originals unreadable.
Production key rotation, backups, retention/legal holds, malware scanning and
approval/payment processing are separate operational/implementation steps.

## API

- `GET /api/reimbursements/options`: supported currency minor units.
- `POST /api/reimbursements`: multipart `data` JSON and one `document` for uploaded
  invoices. KSeF mode has metadata only. Session, origin and CSRF validation apply.
- `GET /api/reimbursements?scope=all|general|UUID&offset=0&limit=50`: scoped requests,
  masked destinations. Limit maximum is 100; managers' results are always their own.
- `GET /api/reimbursements/{id}`: authorized details and review flags.
- `GET /api/reimbursements/{id}/document`: authenticated original download.

The accountant read view can include all workspaces. This step deliberately records
requests for later approval/accounting, and does not change the Budget cash balance
or its posted-invoice projection.


## Unpaid transfer requests

“Request a transfer” (`Wniosek o przelew`) uses the same component, access checks,
private evidence storage and approval snapshots with three numbered sections:
purpose, amount, and invoice/KSeF evidence. It has no reimbursement destination,
personal-payment date or personally-paid declaration. Accounting will verify the
supplier and obtain/verify bank instructions from the invoice or other trusted
source during the later payment preparation workflow; no destination is inferred
and no payment file is generated here.

The shared request table retains an explicit `request_kind` discriminator:
`REIMBURSEMENT` for personally paid claims (also the default for older clients and
existing rows) or `TRANSFER` for unpaid invoices. Database and API constraints forbid
personal payment fields and reimbursement payout details on a transfer request.
The two screens show separately filtered histories. API list filtering uses
`request_kind=TRANSFER` or `request_kind=REIMBURSEMENT` (default). Cross-type duplicate
invoice/file checks remain active to help avoid paying the same invoice twice.
Submitting a transfer request does not post a liability or change budget totals.
Migration `0007` retains existing originals; its downgrade refuses to discard the
request type while any transfer requests exist.


## Status information and accounting replies

All reimbursement and transfer requests now show current review status and a
persistent messages/history panel with submission success, status changes and
custom accountant/admin replies. Updates are append-only and never rewrite the
original or invoice. Project managers can read their own conversations; they cannot
manually change review statuses or send accounting replies. Designated approvers
can accept or reject pending requests. See
[request statuses, permissions and deployment](request-updates.md).


The current approval workflow supersedes the earlier submission-only/manual-review
stage. Requests start In review, apply saved ALL/ANY approvals and automatic
requester acceptance, then route to accounting In progress or close on rejection.
See [approval and notification rules](request-updates.md).
