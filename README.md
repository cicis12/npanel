# NPanel

Accounting software for one Polish foundation. The current implementation is the
PostgreSQL accounting data layer and the user accounts system: SQLAlchemy models,
Alembic migrations, posting guards, historical NBP lookup, a FastAPI account API,
and Next.js account screens. Payment processing and production deployment are not implemented.

The Material 3 shell includes an amber top bar, role-based sidebar, account appearance
menus, centered settings, and a project selector with database-backed Material/uploaded
icons. See [project and icon setup](docs/projects-and-icons.md).

For account setup, first-admin creation, 2FA, access rules, endpoints and deployment
configuration, see [the accounts guide](docs/accounts.md).

## Development setup

Use Python 3.12+ and PostgreSQL 16+ (verified locally on PostgreSQL 18).

```sh
python -m venv .venv
.venv/bin/pip install -e './backend[dev]'
```

Provide a PostgreSQL connection URL through `DATABASE_URL`; do not commit credentials.
For example, with a locally provisioned development database:

```sh
export DATABASE_URL='postgresql+psycopg://localhost/npanel'
cd backend
../.venv/bin/alembic upgrade head
../.venv/bin/alembic check
```

Always install the schema through Alembic. `Base.metadata.create_all()` does not
install the posting and integrity triggers. Migration `0001` refuses to downgrade
when posted entries exist.

## Preview on a local development server

After the one-time setup below and installing frontend dependencies, run:

```sh
./devrun.sh
```

The script loads `backend/.env`, applies Alembic migrations, and starts the backend
on port 8000 and frontend on port 3000 with automatic reloading. Open
**http://localhost:3000**. PostgreSQL must already be running. Press `Ctrl+C` to stop
both servers. It preserves existing auth keys and accounts, and refuses to start
if either port is already occupied. You can also supply configuration through the
environment when no `backend/.env` exists. The frontend receives the same
`APP_ORIGIN` as the backend and redirects page visits to that address, so opening
the `127.0.0.1` link printed by Next.js still works when configured for `localhost`.

To start the servers manually instead, follow these instructions:

Run the backend and frontend in **two separate terminals**, then open
**http://localhost:3000**. These commands assume the checkout is at `~/npanel`;
adjust that path if necessary. PostgreSQL must already be running.

### One-time backend configuration

From `~/npanel/backend`, create or edit `.env` (it is ignored by Git). Use your
intended database URL; the local database discussed during setup was named `np`:

```dotenv
DATABASE_URL='postgresql+psycopg://USER:PASSWORD@localhost:5432/np'
APP_ORIGIN='http://localhost:3000'
AUTH_SECURE_COOKIES=false
AUTH_ENCRYPTION_KEY='YOUR_GENERATED_ENCRYPTION_KEY'
AUTH_TOKEN_PEPPER='YOUR_GENERATED_TOKEN_PEPPER'
```

Replace the example database credentials with your actual connection details.
If you already have auth keys, **keep those same values**. Otherwise generate them
once and copy the two generated values into `.env`:

```sh
cd ~/npanel/backend
../.venv/bin/python -m app.auth.cli generate-keys
```

The app and Alembic do not load this file automatically. Load it into your shell,
apply migrations, then create the first administrator if you have not already:

```sh
set -a
source .env
set +a
../.venv/bin/alembic upgrade head
../.venv/bin/python -m app.auth.cli bootstrap --email your-email@example.org --name 'Your name'
```

Use your own email/name. The bootstrap command prompts for a password of 15–128
characters; there is no default login. Skip bootstrap if an administrator already
exists. Keeping `.env` preserves your auth keys across server restarts.

### Terminal 1: backend

```sh
cd ~/npanel/backend
set -a
source .env
set +a
../.venv/bin/uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000 --no-proxy-headers
```

Leave this running. http://localhost:8000/api/health should return `{"status":"ok"}`.
The API does not expose a Swagger page or a frontend at port 8000.

### Terminal 2: frontend

Use Node.js supported by the pinned Next.js version (verified with Node 26) and
Yarn Classic:

```sh
cd ~/npanel/frontend
yarn install --frozen-lockfile
yarn dev
```

Open **http://localhost:3000** and sign in with the administrator account you created.
The frontend forwards `/api` requests to the backend on port 8000 by default; no
frontend environment file is required for these local settings. Both servers reload
when their source files change. Stop them with `Ctrl+C` in each terminal.

When starting servers manually, use exactly `localhost:3000` in the browser to match `APP_ORIGIN`; switching to
`127.0.0.1:3000` or another port requires updating `APP_ORIGIN` and restarting the
backend. `AUTH_SECURE_COOKIES=false` is a localhost development setting; production
requires HTTPS and secure cookies.

The current preview includes account administration, roles/project assignments,
password and 2FA settings, sessions, project visibility, and access history. It
does not yet include accounting entry screens or payment-request workflows.

## Budget workspace

The Budget screen shows scoped allocated cash, unpaid posted invoices and the
balance after payment, with fuzzy history search. Project managers start in their
assigned project; admins/accountants also have project totals, general-budget and
whole-foundation views. See [budget setup and internal allocations](docs/budget-workspace.md).
Apply migration `0005` and configure the report's cash/payable accounts before
expecting balances; this step does not add invoice entry or payment-processing screens.

## Reimbursement requests and policy notes

The four-section reimbursement form records personally paid expenses, BLIK/bank
instructions and invoice upload or KSeF lookup details for later accountant review.
Apply migrations through `0011`; see [setup, permissions and recovery](docs/reimbursements.md).
The receipt option has been removed. Ongoing decisions and open items for the
foundation's policy are recorded in [accounting-policy notes](docs/accounting-policy-notes.md).

## Verification

```sh
cd backend
../.venv/bin/ruff check app migrations tests
../.venv/bin/ruff format --check app migrations tests
export TEST_DATABASE_URL='postgresql+psycopg://localhost/npanel_test'
../.venv/bin/pytest -q
```

The test database user needs permission to create schemas. Each database test creates
and drops its own random schema. Existing application tables are not used. Without
`TEST_DATABASE_URL`, database tests are explicitly skipped; only rate/service unit
tests run. NBP tests use mocked responses and need no external network.

## Accounting model

The four core tables are `fiscal_accounts`, `journal_entries`, `journal_lines`, and
`projects`. Supporting tables are:

- `users`: stable identities with account state; roles and project memberships are
  separate tables introduced in migration `0002`.
- `project_approvers`: many-to-many approver assignments. Every project must have
  at least one approver at transaction commit. Projects default to `ALL`; `ANY` is
  also supported. This stores configuration, not request approvals or snapshots.
- `journal_counters`: transactional allocation of monthly entry numbers and a
  continuous journal position.

IDs are UUIDs. All financial and rate columns use `NUMERIC`, and the service layer
uses Python `Decimal`. PLN values use `NUMERIC(20,2)`, original-currency amounts
`NUMERIC(24,6)`, and rates `NUMERIC(20,10)`. Original-currency amounts permit currencies
with three minor-unit decimals; currency-specific precision checks remain a future
validation requirement.

Account codes accept a three-digit main account and optional numeric analytical
segments, for example `130-01` or `130-01-001`. Codes and project codes are unique.
No supposedly universal chart of accounts is seeded: the foundation must adopt its
own accounting policy and account mapping. Account categories do not restrict debit
or credit side: either side can be legitimate depending on the operation.

Journal entries additionally record `entry_type`, `journal_position`,
`document_reference`, `operation_date`, `created_at`, and `posted_by`. The document's
date, operation date, and accounting date are separate concepts. Receiving or signing
a document is not necessarily its issue date; the later document module must capture
those separate events where applicable.

Each line records the rate, effective date, source (`PLN`, `NBP`, or `ACTUAL`) and a
reference to the NBP table or actual-conversion evidence. `project_id` is nullable
for foundation-wide transactions. A project allocation does not itself constitute
a fund balance; bank reconciliation, funding restrictions, and budget reports are
separate later features.

## Posting

Create and edit drafts using a SQLAlchemy `Session`. Prepare lines with
`app.accounting.lines.valued_line`, then call
`app.accounting.posting.post_entry(session, entry_id, posted_by)` and commit the
transaction. The function does not commit for the caller. It is an internal service
and must be called only after the future API verifies the authenticated user's
permissions; a supplied UUID does not establish authorization.

PostgreSQL enforces these rules even for direct SQL writes:

- Entries are inserted as unnumbered drafts. Numbers and posting timestamps cannot
  be supplied manually.
- Posting requires at least two lines, an identified posting user, and equal,
  nonzero PLN debit/credit totals. Drafts may be incomplete or unbalanced.
- Values must be positive and finite. PLN amounts must match original amount times
  the stored rate, rounded to grosze. PLN has rate 1. Ordinary NBP quotes must predate
  the operation; actual rates must match its date.
- Posting assigns `type/YYYY/MM/number`, using `accounting_date`, and a separate
  continuous `journal_position`. The monthly counter resets per type and calendar
  month; the journal position continues across months and years. `PK` is the default
  type. This is the chosen internal numbering convention, not a legally prescribed
  string format or a declaration that fiscal years are calendar years.
- Allocations roll back with the transaction. Concurrent postings receive unique
  positions and numbers. Line changes serialize against posting through a parent
  row lock. Repeat posting is rejected.
- Posted entries and lines cannot be updated, deleted, moved, or extended. Ledger
  tables cannot be truncated. Referenced accounts cannot be deleted, or redefined
  after posting. Referenced users/projects cannot be deleted.

Run application access under a dedicated database role without ownership, DDL,
trigger-management, or superuser privileges. Database owners can alter database
protections; triggers are not protection against the infrastructure owner. Current
account API grants are provided in `backend/deployment/runtime-grants.sql`.

## Exchange-rate boundary

`NbpRates.before_operation(currency, operation_date)` queries official HTTPS NBP
tables A/B for the latest publication strictly before the operation, including
weekends/holidays and weekly table B publication. It parses JSON numbers directly
into `Decimal`, stores the publication's table number, and fails if a historical
rate cannot be obtained. It never substitutes today's rate. The lookback is 31
calendar dates; unavailable/discontinued currencies require explicit handling.

For actual bank conversion, supply an `ACTUAL` quote with its effective date and
supporting reference. Selecting the correct legal valuation rule is a responsibility
of the later transaction workflow; not every foreign-currency operation uses an NBP
average. Posting validates dates and arithmetic, but cannot independently prove that
manually supplied NBP values came from the NBP. Use the rate service in application
workflows and restrict writes accordingly.

This initial rate policy covers ordinary transaction recognition. Balance-sheet
valuation, settlement differences, special grant rules, reference-currency valuation
where NBP publishes no direct quote, and any separate tax valuation policies are
not implemented. Positive reversal lines can be represented, but a complete linked
correction workflow and red-storno policy have not been built.

## Remaining compliance work

Before use as the foundation's live books, implement and validate fiscal periods,
period closing, correction references, supporting-document storage and retention,
complete audit history, opening balances, trial balances, currency revaluation,
statutory reporting, backup/recovery, and authorization for each future financial API.
Merely having these four
core tables does not satisfy every requirement of Polish accounting law.

The journal identity, evidence linkage and date design follow the concerns in
Articles 14, 23–25 and 30 of the
[Accounting Act](https://eli.gov.pl/eli/DU/2026/522/ogl).
Review current amendments and the adopted accounting policy when implementing
each workflow. NBP technical references: [official API](https://api.nbp.pl/).

See [the agreed project baseline](docs/project-baseline.md) for future scope.


The **Request a transfer / Wniosek o przelew** workspace records unpaid invoice
requests with purpose, amount and invoice/KSeF evidence. It omits personal repayment
details and stores a separate request type for later accountant handling. See
[request workflow and deployment](docs/reimbursements.md#unpaid-transfer-requests).

## Signature requests

**Wniosek o podpis / Request a signature** records a title, description and private
file upload, including already signed files preserved unchanged. Authors, admins and
designated project approvers can read requests and download originals. The admin signing workflow comes later.
Apply migrations through `0011` and update restricted runtime grants and private
storage permissions; see [signature requests](docs/signature-requests.md).


All three request screens include review status badges and a Messages panel with
persistent submission success, status history and accountant/admin replies.
Apply migrations through `0011` and reapply restricted runtime grants; see
[request updates](docs/request-updates.md). Internal approval uses the saved project
ALL/ANY rule or any active admin for general requests. Payment and accounting are handled in the separate accountant workspace; signing
remains a later step.

The separate **Wiadomości / Messages** inbox collects accessible request threads
across projects. Red dots in the sidebar and top bar indicate unread replies,
status updates, or new requests for finance reviewers. Read state is stored per
user/event and shared with conversations on the original request screens.
Apply migrations through `0011` and reapply restricted runtime grants.


Requests now use saved project ALL/ANY approvals, automatic requester acceptance
when designated, immediate closure with reason on rejection, and targeted handoff
notifications. General-budget requests require ANY active admin. The complete form,
decision choices and history are available in Messages. Financial processing is
available in the accountant workspace; signing remains deferred. See [current workflow](docs/request-updates.md).

The accountant workspace adds approved reimbursement/transfer lists, reviewed
expense templates, an accounting queue, domestic PLN Elixir-0 exports and separate
bank-evidence-backed settlement. Apply migration `0012` and current runtime grants.
See [accountant workflow, accounting boundaries and KSeF backlog](docs/accountant-workspace.md).

Finance users can configure the chart in **Zarządzanie kontami**, view each account's
ledger and generate **Zestawienie obrotów i sald**. Migration `0014` seeds incomplete
starter accounts and prevents their use until configured. Existing chart definitions
are preserved. See [account management and reports](docs/chart-of-accounts.md).
