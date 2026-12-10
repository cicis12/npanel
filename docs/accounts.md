# User accounts

The account system includes a FastAPI API and Polish/English Next.js screens with
the supplied amber/light-green palette and light/dark appearance options. The screens
cover sign-in, invitation activation/password reset, security settings, sessions,
admin user management and access history. Project pages list and create projects with
icons; see [project setup](projects-and-icons.md). Balances, requests, bank exports
and signing workflows are later modules.

## Set up the backend

Install the backend as described in the root README. From `backend`, generate the
two independent secrets locally:

```sh
../.venv/bin/python -m app.auth.cli generate-keys
```

Save those values securely and provide these environment variables:

- `DATABASE_URL`: PostgreSQL SQLAlchemy URL (`postgresql+psycopg://...`).
- `APP_ORIGIN`: exact browser origin, without a trailing slash or path; for example
  `https://npanel.example.org`.
- `AUTH_ENCRYPTION_KEY`: generated Fernet key; encrypts authenticator secrets.
- `AUTH_TOKEN_PEPPER`: generated independent secret; hashes sessions, activation/reset
  tokens, recovery codes and throttle identifiers.
- `AUTH_SECURE_COOKIES`: defaults to `true`. `false` is allowed only with a localhost
  or `127.0.0.1` HTTP origin for development.

`.env.example` documents the variables; the app does not automatically load `.env`.
Provide them through your process manager or export them in the shell. Do not put
secrets in frontend variables, source control, screenshots or shared command logs.

Run migrations with a database owner/migration role. Then bootstrap the first admin:

```sh
../.venv/bin/alembic upgrade head
../.venv/bin/python -m app.auth.cli bootstrap --email admin@example.org --name 'Administrator'
```

The CLI prompts for a password and confirmation without echoing it. It refuses to
create another administrator if an admin role already exists. There are no default
credentials and no public registration/bootstrap endpoint. Existing identity-only
rows remain inactive after migration; they are never assigned passwords or roles
automatically. Invitations require a unique email address.

Provision a separate non-owner runtime database login, then apply
`backend/deployment/runtime-grants.sql` as the owner with `runtime_role` set to that
login. It grants the current API only the needed table access and never grants DDL,
TRUNCATE, user deletion, or audit editing. The runtime login must not inherit owner
privileges or have CREATE privileges on the application schema. Use the restricted
URL for Uvicorn, not the migration owner's URL.

```sh
../.venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --no-proxy-headers
```

The API does not expose OpenAPI/Swagger pages. Run it behind the same origin as the
frontend; no cross-origin access is enabled. HTTPS is required in production.

`GET /api/health` checks connectivity and the schema needed for project/session
loading. A missing migration returns 503 `database_not_ready`, rather than a false
healthy response. Run `alembic upgrade head` before starting an updated backend.
The frontend distinguishes schema, database, network and invalid-response errors.
"Reload data" retries reads only; it does not resubmit a previous write operation.

## Run the frontend

Use a Node.js release supported by the pinned Next.js version (verified with Node 26)
and Yarn Classic. From `frontend`:

```sh
yarn install --frozen-lockfile
yarn dev
```

For local development set backend `APP_ORIGIN=http://localhost:3000` and
`AUTH_SECURE_COOKIES=false`, and visit that exact origin. The frontend defaults to
proxying `/api` to `http://127.0.0.1:8000`; override `BACKEND_URL` server-side if needed.
This must be set at build time for production rewrites. Cookie and Origin protections
are checked by FastAPI regardless of whether a control is hidden in the UI.

For production, `yarn build` followed by `yarn start` serves the frontend on loopback.
Place a TLS reverse proxy in front. Requests use secure HttpOnly host-only cookies,
SameSite Strict, session-bound CSRF tokens, and exact Origin checks on unsafe methods.
Next.js uses per-response CSP nonces to block untrusted parser-inserted scripts in production.
The frontend does not store credentials or session tokens in localStorage. Only the
language and theme preferences are stored there. QR images are generated locally.

## Roles and projects

- Admin: all account management and all project visibility.
- Accountant: organisation-wide project visibility and the accounting capability.
- Project Manager: only explicitly assigned projects.
- Roles are additive; memberships are independent. Users can have multiple roles,
  multiple projects, or no projects. An account with no roles still manages its own
  password, 2FA and sessions.
- Project approvers remain a separate project-specific assignment. Approver or main
  project administrator references do not automatically grant organisation-wide
  access. Use explicit manager memberships for project manager visibility.
- User accounts are deactivated, not deleted, so accounting/audit references survive.
- Admin changes to roles/memberships or account status revoke all target sessions.
  The last active, credentialed admin cannot be disabled or demoted through the API.
- There is no separate head-accountant role yet; all Accountants have global financial
  scope as agreed. Future financial endpoints must use `require_accounting` where
  appropriate and enforce accounting capability and
  project/line filtering; these account screens do not expose journal data.

Every account API mutation takes a shared PostgreSQL advisory lock exclusively;
reads take the same lock in shared mode. For the agreed low user volume, this keeps
last-admin checks, one-use MFA/token consumption and session revocation consistent
across API workers. It intentionally serializes identity mutations. Future high-volume
deployment would need finer locks and a security review before changing this.

## Admin user preview

The admin top bar includes **Preview as**. Select an active user to view the app with
that user's roles and explicit project memberships. A persistent banner identifies
the preview and offers **Exit preview**. A preview survives reloads and applies to
the original admin session, including other tabs sharing that session cookie.

Preview is read-only, including when previewing another admin. The server blocks
account/security changes, payment-related future mutations using the common database
dependency, and public authentication mutations while the preview is active. The
target's sessions and authentication secrets are never exposed. The original admin
session is retained; no login/session is created for the selected user.

Starting/switching preview requires admin permissions and CSRF validation in an active
session. Preview does not require password re-entry. Start/end events
record the actual admin and selected user in the audit. If the selected user becomes
inactive, the next authenticated read restores the original admin view. Non-admins
cannot access preview controls or endpoints. Apply migration `0003` before deploying
this frontend version.

## Invitations, passwords and recovery

Admins create identities, roles and project memberships, then receive a single-use
activation URL valid for 48 hours. The app does not send emails: deliver links only
to the intended recipient through a secure channel. Tokens live in URL fragments
and are removed from the address bar when the activation screen reads them. They
are not included in HTTP request URLs or referrers.

Passwords are 15–128 characters, stored with salted Argon2id (64 MiB memory, three
iterations, one lane). Existing hashes are upgraded on successful authentication
if their configured parameters change. No password complexity pattern or forced
periodic expiry is imposed. There is no breached-password service integration.

Admins can issue 30-minute reset links from their active signed-in session. They cannot
choose a replacement password for another user through the API. Reset links retain
the user's enrolled 2FA requirement; password changes/resets retire earlier links,
clear pending MFA enrollment, and revoke prior sessions. Activation/reset does not
automatically sign the browser in.

2FA is optional for every role, following the user's latest policy. Setup uses a
10-minute pending encrypted TOTP secret and only enables 2FA after verifying an app
code. Each six-digit code is usable once, with a ±1 time-step allowance. Keep server
clocks synchronized. Setup/confirmation, project management and admin mutations use the
active authenticated session without periodic password confirmation. Password changes, disabling 2FA and regenerating recovery
codes require the password and, when enrolled, an unused second factor.

Ten random recovery codes are shown once; only keyed hashes are retained. Each code
works once. Regenerating codes invalidates all old codes. Security changes rotate the
current session and revoke other sessions. When both the authenticator and recovery codes are lost, there is no
automatic admin bypass; an audited manual recovery policy remains an operational
decision before live use.

Sessions have a 12-hour absolute lifetime and a 30-minute server-observed idle limit.
Users can list and revoke their own sessions. Session tokens have 256 bits of random
entropy and are stored only as keyed hashes. A password-only MFA challenge expires
after five minutes and cannot access authenticated endpoints.

## Rate limits and audit

Database-backed fixed-window limits persist across workers and rejected requests.
Each public credential/factor operation allows up to 60 attempts per direct peer IP
and 10 per subject/token in 15 minutes; credential-changing security actions use the same
per-operation limits. Successful attempts also count. Errors do not distinguish unknown
accounts from invalid/disabled credentials. Validation responses never echo supplied
passwords, codes or tokens.

Proxy headers are untrusted by default. When using the Next.js rewrite, peer-IP limits
may aggregate users behind that proxy; per-account/token limits still apply. Before
trusting client-IP forwarding, configure a controlled edge that replaces untrusted
forwarded headers and a precise Uvicorn proxy allowlist. Add edge request-size and
connection limits for deployment.

The append-only account audit records successful authentication/security events,
access changes and rejected authentication attempts. Browser user-agent metadata is
kept on sessions. Raw passwords, session/activation tokens, TOTP seeds, recovery codes,
request bodies and raw IP addresses are not written to this audit. Decide and document
security-log retention and authorised access before storing real user data. Audit
deletion is deliberately unavailable to the runtime API; any retention/archive process
will need a privileged, reviewed implementation.

Periodically run the local cleanup command through your scheduler:

```sh
../.venv/bin/python -m app.auth.cli prune-expired
```

It removes expired session/account tokens and throttle windows older than one day,
not identities or audit history. No schedule has been installed automatically.

## Portability and verification

Back up PostgreSQL and preserve both auth secrets separately with restricted access.
Losing the encryption key prevents decrypting enrolled authenticator secrets. Changing
the token pepper invalidates sessions, activation/reset links and recovery codes.
There is no automated key-rotation workflow yet. A machine move must carry these
secrets, the database, dependency manifests/lockfile, and the same public origin or
an explicitly updated origin configuration. Do not regenerate keys on every startup.
`backend/requirements.lock` records the tested backend and verification dependency
versions; install it with `pip install -r requirements.lock` to reproduce that environment.

Run backend tests as in the root README. Frontend checks:

```sh
yarn typecheck
yarn format:check
yarn build
export TEST_DATABASE_URL='postgresql+psycopg://localhost/npanel_test'
yarn test:e2e
```

Install the Playwright Chromium browser once if unavailable (`yarn playwright install chromium`).
Browser tests start their own loopback API/frontend and seed only a disposable random
database schema. They require a test database user allowed to create schemas, and
ports 8000/3000 free. The backend runtime-grant test additionally requires CREATEROLE
and explicitly skips that check without it. Do not expose the browser-test API publicly. Browser screenshots,
traces, reports or artifacts can contain secrets: traces are disabled; the automated
screenshots capture the empty login form and the fixture admin's security screen
before any secret is shown, in a temporary directory.

If the default ports are occupied, set `E2E_API_PORT` and `E2E_WEB_PORT` for the
browser tests. Build the frontend with a matching `BACKEND_URL` for the chosen API
port, then rebuild with your normal `BACKEND_URL` before regular use.

Security implementation references:
[OWASP password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html),
[OWASP MFA](https://cheatsheetseries.owasp.org/cheatsheets/Multifactor_Authentication_Cheat_Sheet.html).
