# Project shell and icons

The UI follows the supplied references: amber top bar (darker amber in dark mode),
logo and larger, bold page title on the left, with account controls and the project
selector on the right. The top bar is 64 pixels high; controls share a 44-pixel
height and a common centerline. There is no foundation
finance label at the bottom of the sidebar.
The account menu contains settings, language, light/dark appearance and sign-out.
The left navigation shows working services available to the effective user; on mobile
it opens as a modal drawer. Settings use centered, grouped rows that open their working
security or preference panels. The existing read-only admin preview remains in the
top bar under the eye icon.

Project selection persists per user in localStorage. Only projects returned by the
server are selectable; invalid/stale selections are discarded. "All projects" means
all projects that user can access. Project selection filters the project page and
provides context for future project services. Account settings and user administration
remain global. There are no placeholder financial reports or invented project balances.

## Migration and permissions

Apply migration `0004` with `alembic upgrade head`. Existing projects receive the
Material folder icon. New project metadata records either `icon_name` or a private
`icon_object_key` plus its content type. The check constraint prevents mixed/incomplete
icon representations.

Reapply `backend/deployment/runtime-grants.sql` to the runtime role. Admin project
creation and editing need INSERT and column-limited UPDATE on projects, plus
INSERT/DELETE on the approver links. The role cannot change project creation metadata,
delete projects, truncate tables, or manage the schema.

Only admins can create and edit projects, enforced in both the API and UI. Each
project has an Edit action on the Projects page. The form collects code, name,
dates, main project admin, approvers, multiple managers, active/archived status and
icon choice, and opens with saved values when editing. Archived projects remain
visible as historical records. All approvers must accept by default; ANY remains
configurable. At least one approver is required, and all selected people must be
active. Self-approval remains allowed.

Managers can be selected from all active users, including users who do not yet
have a Project Manager role. Saving adds that role without removing other roles.
The main project admin is included in project memberships. Updating a project's
manager list replaces only that project's assignments; other projects are preserved.
Removing a manager leaves their global role in place for their other assignments.
Admins and accountants retain access to all projects. Existing sessions immediately
use the new scope on their next API request. Creation/editing and assignment changes
are recorded as audit events.

`PUT /api/admin/projects/{id}` accepts the same multipart `data` JSON and optional
`icon` as creation. It replaces editable details and assignments while preserving
`created_by` and `created_at`. Omit `icon_name` (or set it to null) and omit the file
to preserve the existing icon; choose a Material name or upload a file to replace it.
The original icon is removed only after a successful database commit. Failed edits
preserve the old details, assignments and icon. The database schema is unchanged;
restricted deployments must reapply the updated runtime grants.

## Icon formats and access

Ten bundled Material choices are available without storage configuration. Icons are
local SVG geometry from Google's Material Icons under Apache-2.0; the license is in
`frontend/licenses/material-icons.txt`. No remote icon font, icon CDN, or full MUI
component library is loaded. Semantic light/dark, shield and finance names use the
matching Material sunny/moon, verified-user and payment glyphs where applicable.

Custom icons accept PNG, JPEG, WebP or static SVG, up to 256 KiB. Raster dimensions
are capped at 4096 per side and four million pixels, then resized to at most 256×256
and re-encoded as PNG without source metadata. Animated files are rejected. MIME type
and filename are not trusted. Object keys are random; original filenames are not used.

SVG must have a viewBox and may contain static shapes, groups, titles and descriptions.
DTD/entities, scripts, event handlers, CSS/style attributes, escaped CSS values, links,
external resources, HTML, animation, filters and other unsupported elements are
rejected. Valid SVG is reconstructed before storage. Assets are rendered as images,
never inserted into app HTML; the download response adds a restrictive CSP/sandbox.

`GET /api/projects/{id}/icon` checks the same effective project permissions as the
project API. The bucket remains private; the browser never receives storage credentials
or a public/signed object URL. An inaccessible project returns 404. Project creation
and uploads are blocked in admin preview.

## Storage configuration

Set these on the **backend**, not in public frontend variables:

- `S3_BUCKET`: private bucket for assets.
- `S3_ENDPOINT_URL`: provider endpoint supplied for the chosen jurisdiction/account.
  Omit for standard AWS S3.
- `S3_REGION`: region expected by the provider (`auto` for R2). Without a custom
  endpoint or explicit region the SDK uses its normal AWS region configuration.
- `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and optionally `AWS_SESSION_TOKEN`,
  or another securely configured standard SDK credential provider.

Grant the backend only the required object operations on `project-icons/*`:
PutObject, GetObject and DeleteObject. Bucket jurisdiction, provider contract and
backup policy must be configured for the foundation; the app does not infer them
from a provider's name. No cloud bucket has been created or written during development.

If S3 is not configured in production, built-in icons work and custom uploads return
a clear storage-unavailable error. There is no silent production filesystem fallback.
Localhost development with insecure development cookies uses `ICON_STORAGE_ROOT`
(default `.local/assets`, relative to the backend working directory). Tests use only
temporary files, memory storage, or SDK stubs.

Creation validates the project and image before uploading. Duplicate/invalid projects
do not upload objects. If storage or the database transaction fails, the project rolls
back and the backend attempts object cleanup. A cleanup failure is logged and may
leave a private orphan for maintenance; no incomplete project is committed.
Success is returned only after the database commit. Icon reads complete their
authorization transaction before contacting storage, so storage retries do not hold
the identity lock.

For moving the app, preserve the project metadata database and copy the private
`project-icons/` objects, or the development asset directory. Point the destination at
the corresponding bucket/root. Uploaded icons are not embedded into database backups.

## Activity badge

Projects have an admin-editable `activity_type`: `PAID` (Działalność odpłatna)
or `UNPAID` (Działalność nieodpłatna), shown beside their status and approval rule.
Migration 0013 classifies existing projects as PAID, reflecting the foundation's
previously specified ticket-funded activity. New projects also default to PAID.
Older API clients that omit the field during editing preserve its saved value.
This field is project metadata; it does not reclassify historical journal entries.
