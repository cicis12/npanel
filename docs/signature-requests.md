# Signature requests

The **Wniosek o podpis / Request a signature** workspace collects three items:
request title, description/reason, and one original file. It records an initially `SUBMITTED`
request with a derived In review approval status, followed by administrator handling
after acceptance; see [request history and messages](request-updates.md). It does not sign, verify an existing
signature, mark a document as legally valid, or post anything to accounting.

## Files and existing signatures

Any file format is accepted up to 20 MiB, including PDF, signed XML, CMS/P7M and
ASiC containers. No conversion, PDF re-saving, signature removal, archive unpacking,
OCR or rendering occurs. A detached signature and its document can be submitted
together in a single archive. Keeping every required component is the requester's
responsibility at this stage; the application does not inspect the package.

Original bytes are hashed with SHA-256, encrypted using the existing persistent
application encryption key, and stored privately under
`signature-documents/<random UUID>.bin`. Original filename (safe basename), byte
length, checksum, requester, purpose, project and creation time are retained.
Downloads decrypt and verify bytes and size, then force an inert attachment with
no-store, nosniff, sandbox CSP and frame denial. Filename and uploaded MIME type
never cause inline execution. Upload and streamed HTTP body sizes are bounded.
Files are not malware-scanned; use the existing safe review procedures before
opening downloaded documents.

Encryption is reversible storage protection; the downloaded original is unchanged.
Neither an upload nor the presence of a signed-looking filename proves that a
signature is valid. The later signing workflow must validate existing signatures
before adding signatures and preserve the original alongside subsequent versions.

## Access and snapshots

- Managers submit to active assigned projects. Admins/accountants can submit to
  active projects and the general (non-project) scope. Aggregate scopes are not
  submission destinations and hide the navigation item.
- Requests, descriptions, original files and conversations are readable by the
  requester, admins and designated project approvers. The accountant role alone
  does not grant access to other users' signature requests. Owners retain access to their earlier requests
  after losing project membership; submission checks use current membership.
- Project ALL/ANY policy and designated approvers are snapshotted. A designated
  requester automatically accepts their own request. General requests require any
  active admin. Internal acceptance does not determine the legally authorized signer.
- Admin preview uses the effective user's read permissions, forbids submission and
  audits access with the actual admin and request reference.
- Submitted originals and approval snapshots cannot be updated/deleted through
  the runtime DB role; database triggers also protect them from accidental rewrites.
  A per-requester UUID and keyed digest make identical retries idempotent and reject
  a reused UUID with different content. Storage/commit failures roll back the row
  and attempt removal of the uploaded private object.

## API and deployment

- `POST /api/signature-requests`: multipart `data` JSON (`client_token`, nullable
  `project_id`, `title`, `description`) plus `document`. Session/origin/CSRF checks.
- `GET /api/signature-requests?scope=all|general|UUID&offset=0&limit=50`: newest first,
  max limit 100. Non-admin results are always their own.
- `GET /api/signature-requests/{id}`: authorized purpose and original metadata.
- `GET /api/signature-requests/{id}/document`: authenticated original download.

Apply Alembic through `0011` and reapply `backend/deployment/runtime-grants.sql` to restricted
runtime roles. Extend private S3/R2 permissions to `signature-documents/*` for
Put/Get/Delete (rollback cleanup), with no public ACL. Back up this prefix, database
and persistent encryption key together, using the existing S3-compatible adapter.
`./devrun.sh` applies migrations at startup. Downgrade refuses to discard retained
signature requests; there is no example-data seed in the application database.

## Later signing workflow

The administrator signing view and integration with podpis kwalifikowany, zaufany
or osobisty are deferred as requested. Before implementation, define provider and
format support, the foundation's authorized representatives and representation
rules, project approval versus actual signing authority, verification of existing
signatures and detached components, validation evidence/timestamps, and immutable
links between original and countersigned versions. Never substitute a scanned
signature graphic or a submitted request status for cryptographic signing.


The current workflow requires snapshotted project approvals (ANY active admin for
non-project requests), with requester self-acceptance where designated. Quorum sends
an In-progress notice to the admin processing queue; rejection closes with a reason.
Signature originals may be read by their author, required approvers and admins.
Accounting access alone does not grant signature processing access. This supersedes
the former universal finance-review access; see [current workflow](request-updates.md).
