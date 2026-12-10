# Request approvals, routing and messages

Reimbursements, transfers and signature requests use a single approval workflow.
The original form and private document remain immutable. The API projects current
status from saved approvers and append-only decisions, rather than allowing a
reviewer to set statuses manually.

## Submission and quorum

Every submission starts **In review / W weryfikacji**. Project approvers and the
ALL/ANY rule are copied from the original project's submission-time snapshot.
Later changes to the project do not alter an existing request's required people
or rule. A designated approver can read the entire request and original attachment,
without acquiring access to unrelated project budgets, requests or documents.

If the requester is a required approver, their acceptance is recorded automatically
with an explicit history entry; no approval prompt is delivered to them. With ALL,
the request waits for the remaining required people. With ANY, their automatic
acceptance is enough to complete approval immediately.

General-budget requests use **ANY active admin**, as selected by the user. The
initial admins are recorded; a newly eligible active admin can also decide while
the request is pending, and is recorded as a decider. Demoted admins cannot keep
approval rights or notifications merely because they were admins at submission.
An admin requester automatically accepts their own general-budget request.

An ALL project with an inactive required approver, or an ANY project with no active
approver, rejects new submission with a configuration error. Existing snapshots
are never silently reduced. A retained request with no usable approvers must remain
pending until handled explicitly; an empty approver set never satisfies quorum.

## Decisions and statuses

The inbox opens a read-only rendering of the entire submitted form, including
amount/currency, personal payment declaration/date, reimbursement destination,
invoice/KSeF metadata or signature document as applicable. Private originals are
available only through authenticated attachment downloads. Files are not rendered,
converted or treated as verified signatures.

Below the form, a required approver chooses **Accept / Akceptuję** or
**Reject / Odrzucam**, with a mandatory reason for rejection, then confirms the
choice. Decisions are permanent and unique per person/request. They retain the
actor, server timestamp, automatic/manual flag and encrypted rejection reason.
Request versions, nonce retries and authorization checks are server-side; preview
cannot make decisions, send replies or mark items read.

- **IN_REVIEW:** one or more approvals are still required.
- **IN_PROGRESS:** ALL required people accepted, or one accepted under ANY.
- **CLOSED:** a required person rejected the pending request, with a reason.

A rejection closes the request immediately and notifies the requester with its
reason. Other pending approval prompts become inactive. After ANY acceptance has
completed approval, late approvals/rejections are refused; under ALL, a rejection
also ends the stage and refuses remaining decisions. Concurrent requests are
serialized, and each completed quorum creates one processing handoff.

There is no general status dropdown. The old status endpoint returns a managed-
status error. Historical review labels remain in history, but are not approval
records. No status choice here executes a bank transfer, posts a journal entry,
settles an invoice, performs KSeF verification or adds an electronic signature.

## Processing notifications

Once quorum is met, the request becomes In progress and receives a persistent
processing notice addressed to:

- **ACCOUNTANT** for reimbursements and transfers;
- **ADMIN** for signature requests.

These are role queues, so eligible users added later can see the backlog. The
requester also receives the status/handoff information. If the requester is also
a processor, the processing notice is distinct from the suppressed self-approval
prompt. The processing views and execution actions are deferred. Existing custom
replies are available to the appropriate processors after approval; admins retain
full access, including financial follow-up. Unrelated managers cannot read them.

Required approvers receive approval notices while their decision is needed. Merely
having an accounting/admin role does not create every pending approval notification.
Admins may still inspect requests through their management access. Accounting users
can inspect financial requests; signature content is limited to its author, required
approvers and admins.

## History and unread state

The **History / Historia** section follows the decision controls and records original
submission, workflow activation, automatic acceptance, individual accept/reject
choices and reasons, processing routing, and custom replies with timestamps and
authors. Rejected requests retain the complete original and history.

The full-width global **Wiadomości / Messages** inbox shows title and coloured status,
then sender/type/project. Blue dots and bold text mark unread rows; red dots on
navigation signal unread routed information. Approval notices stop counting as
unread after their stage ends or that person decides. Other users' relevant info
and processing notices retain per-user/per-event read receipts.

Opening a conversation marks only its loaded events as read in a visible tab.
Listing/previews/counts do not mark read, and updates arriving after loading remain
unread. Reading never counts as accepting. History and inboxes refresh while open;
there are no email, push or external messages.

## API and storage

For `/api/reimbursements/{id}` and `/api/signature-requests/{id}`:

- `GET /messages?offset=0&limit=50`: history, derived status, approver decisions,
  current user's `can_decide`/`can_reply`, and processing destination.
- `POST /approval`: `{client_token, decision: ACCEPT|REJECT, reason}`. Rejections
  require a reason; the server identifies the current user and required approvers.
- `POST /messages`: `{client_token, body}` for authorized processing follow-up.
- `POST /read`: `{event_ids: [...]}` for idempotent per-user read receipts.
- `POST /status`: retained for old clients but refuses manual status changes.

Global `GET /api/messages` and `/api/messages/unread` use explicit deliveries and
current participation/roles. Replies and rejection reasons are encrypted at rest.
Read/write access is audited with the actual session user and original reference.

Apply migrations through **0011** and reapply `backend/deployment/runtime-grants.sql`.
Approval snapshots, decisions and deliveries are SELECT/INSERT only to the runtime
role, protected from rewriting by triggers. A database function derives status;
a decision insert guard checks required membership, active accounts and an open
stage. Original submission/documents and journal data are not rewritten.

Migration retains old messages and original forms. Previously rejected requests
stay closed with their old reason/history. Other old review labels do not bypass
approval; saved approver rules are adopted and requester self-acceptance is recorded
where applicable. Requests already satisfying self-approval are routed. Migration
rollback refuses to discard retained workflows. Back up these tables, private files
and persistent encryption keys together. No example data is seeded into the
application database.
