import hmac
import json

from sqlalchemy import select

from app.accounting.models import User
from app.approvals import service as approvals
from app.approvals.models import ApprovalDecision
from app.auth import service as auth
from app.auth.security import AuthError
from app.request_updates.models import RequestUpdate
from app.request_updates.validation import StatusChange
from app.signatures.models import SignatureRequest


def target(row):
    return (
        RequestUpdate.signature_id
        if isinstance(row, SignatureRequest)
        else RequestUpdate.reimbursement_id
    ) == row.id


def latest_status(db, row):
    return db.scalar(
        select(RequestUpdate)
        .where(target(row), RequestUpdate.status.is_not(None))
        .order_by(RequestUpdate.sequence.desc())
        .limit(1)
    )


def current_status(db, row):
    workflow = approvals.workflow_for(db, row)
    if workflow:
        return approvals.phase(db, workflow)
    event = latest_status(db, row)
    return event.status if event else row.status


def event_view(db, settings, event):
    author = db.get(User, event.author_id)
    decision = db.get(ApprovalDecision, event.decision_id) if event.decision_id else None
    body = decision.reason_encrypted if decision else event.body_encrypted
    return {
        "id": str(event.id),
        "kind": event.kind,
        "status": event.status,
        "body": settings.decrypt(body) if body else None,
        "author_id": str(event.author_id),
        "author_name": author.display_name,
        "created_at": event.created_at.isoformat(),
        "decision": decision.decision if decision else None,
        "automatic": decision.automatic if decision else False,
        "destination": ("ADMIN" if event.signature_id else "ACCOUNTANT")
        if event.kind == "ROUTED"
        else None,
    }


def timeline(db, settings, row, actor, offset=0, limit=50):
    latest = latest_status(db, row)
    workflow = approvals.describe(db, actor, row)
    records = list(
        db.scalars(
            select(RequestUpdate)
            .where(target(row))
            .order_by(RequestUpdate.sequence.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    )
    more = len(records) > limit
    events = [event_view(db, settings, record) for record in reversed(records[:limit])]
    if not more:
        creator = db.get(User, row.requester_id)
        events.insert(
            0,
            {
                "id": str(row.id),
                "kind": "SUBMITTED",
                "status": "IN_REVIEW",
                "body": None,
                "author_id": str(row.requester_id),
                "author_name": creator.display_name,
                "created_at": row.created_at.isoformat(),
                "decision": None,
                "automatic": False,
                "destination": None,
            },
        )
    return {
        "status": current_status(db, row),
        "status_version": str(latest.id if latest else row.id),
        "allowed_statuses": [],
        "workflow": workflow,
        "events": events,
        "has_older": more,
        "offset": offset,
    }


def append(db, settings, row, actor, body):
    if isinstance(body, StatusChange):
        raise AuthError("approval_status_managed", 409)
    if not approvals.can_process(db, actor, row):
        raise AuthError("forbidden", 403)
    digest = settings.digest(
        "request-update:"
        + json.dumps(
            {
                "kind": "MESSAGE",
                "author_id": str(actor.id),
                "data": body.model_dump(mode="json", exclude={"client_token"}),
            },
            sort_keys=True,
        )
    )
    existing = db.scalar(
        select(RequestUpdate).where(target(row), RequestUpdate.client_token == body.client_token)
    )
    if existing:
        if not hmac.compare_digest(existing.request_hash, digest):
            raise AuthError("submission_changed", 409)
        return existing, False
    values = {"signature_id" if isinstance(row, SignatureRequest) else "reimbursement_id": row.id}
    event = RequestUpdate(
        **values,
        author_id=actor.id,
        client_token=body.client_token,
        request_hash=digest,
        kind="MESSAGE",
        body_encrypted=settings.encrypt(body.body),
    )
    db.add(event)
    db.flush()
    approvals.deliver(db, event, "INFO", user_id=row.requester_id)
    auth.audit(db, "request_reply_sent", actor, db.get(User, row.requester_id), reference_id=row.id)
    return event, True
