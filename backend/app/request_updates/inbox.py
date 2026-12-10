import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from app.accounting.models import Project, User
from app.approvals.models import (
    ApprovalDecision,
    RequestDelivery,
    RequestWorkflow,
    WorkflowApprover,
)
from app.approvals.service import phase_sql
from app.auth import service as auth
from app.auth.security import AuthError
from app.reimbursements.models import ReimbursementRequest
from app.request_updates.models import RequestRead, RequestUpdate
from app.request_updates.service import target
from app.signatures.models import SignatureRequest


def accessible_events(db, actor):
    queries = []
    roles = [str(role) for role in auth.roles(db, actor.id)]
    recipient = sa.or_(RequestDelivery.user_id == actor.id, RequestDelivery.role.in_(roles))
    for model, family in (
        (ReimbursementRequest, "reimbursements"),
        (SignatureRequest, "signature-requests"),
    ):
        workflow_link = (
            RequestWorkflow.reimbursement_id
            if model is ReimbursementRequest
            else RequestWorkflow.signature_id
        )
        update_link = (
            RequestUpdate.reimbursement_id
            if model is ReimbursementRequest
            else RequestUpdate.signature_id
        )
        required = sa.and_(
            model.project_id.is_not(None),
            sa.exists(
                sa.select(WorkflowApprover.user_id)
                .where(
                    WorkflowApprover.workflow_id == RequestWorkflow.id,
                    WorkflowApprover.user_id == actor.id,
                )
                .correlate(RequestWorkflow)
            ),
        )
        delivered = sa.exists(
            sa.select(RequestDelivery.id)
            .join(RequestUpdate, RequestUpdate.id == RequestDelivery.update_id)
            .where(update_link == model.id, recipient)
            .correlate(model)
        )
        allowed = sa.or_(model.requester_id == actor.id, required, delivered)
        already_decided = sa.exists(
            sa.select(ApprovalDecision.id)
            .where(
                ApprovalDecision.workflow_id == RequestWorkflow.id,
                ApprovalDecision.approver_id == actor.id,
            )
            .correlate(RequestWorkflow)
        )
        active_delivery = sa.exists(
            sa.select(RequestDelivery.id)
            .where(
                RequestDelivery.update_id == RequestUpdate.id,
                recipient,
                sa.or_(
                    sa.and_(
                        RequestDelivery.purpose == "APPROVAL",
                        phase_sql() == "IN_REVIEW",
                        ~already_decided,
                    ),
                    sa.and_(RequestDelivery.purpose == "PROCESSING", phase_sql() == "IN_PROGRESS"),
                    RequestDelivery.purpose == "INFO",
                ),
                sa.or_(
                    RequestUpdate.author_id != actor.id, RequestDelivery.purpose == "PROCESSING"
                ),
            )
            .correlate(RequestUpdate, RequestWorkflow)
        )
        kind = model.request_kind if model is ReimbursementRequest else sa.literal("SIGNATURE")
        common = [
            model.id.label("request_id"),
            sa.literal(family).label("family"),
            kind.label("request_kind"),
            model.requester_id,
            model.project_id,
            model.title,
            phase_sql().label("current_status"),
        ]
        queries.append(
            sa.select(
                *common,
                model.id.label("event_id"),
                sa.literal("SUBMITTED").label("kind"),
                model.requester_id.label("author_id"),
                model.created_at.label("occurred_at"),
                sa.literal(0, type_=sa.BigInteger).label("sequence"),
                sa.cast(sa.null(), sa.Text).label("body_encrypted"),
                sa.false().label("notify"),
            )
            .join(RequestWorkflow, workflow_link == model.id)
            .where(allowed)
        )
        queries.append(
            sa.select(
                *common,
                RequestUpdate.id.label("event_id"),
                RequestUpdate.kind,
                RequestUpdate.author_id,
                RequestUpdate.created_at.label("occurred_at"),
                RequestUpdate.sequence,
                sa.func.coalesce(
                    ApprovalDecision.reason_encrypted, RequestUpdate.body_encrypted
                ).label("body_encrypted"),
                active_delivery.label("notify"),
            )
            .select_from(model)
            .join(RequestWorkflow, workflow_link == model.id)
            .join(RequestUpdate, update_link == model.id)
            .outerjoin(ApprovalDecision, ApprovalDecision.id == RequestUpdate.decision_id)
            .where(allowed)
        )
    return sa.union_all(*queries).subquery("inbox_events")


def unread_expression(events, actor):
    receipt = sa.exists(
        sa.select(RequestRead.id).where(
            RequestRead.user_id == actor.id,
            sa.or_(
                sa.and_(events.c.kind != "SUBMITTED", RequestRead.update_id == events.c.event_id),
                sa.and_(
                    events.c.kind == "SUBMITTED",
                    events.c.family == "reimbursements",
                    RequestRead.reimbursement_id == events.c.request_id,
                ),
                sa.and_(
                    events.c.kind == "SUBMITTED",
                    events.c.family == "signature-requests",
                    RequestRead.signature_id == events.c.request_id,
                ),
            ),
        )
    )
    return sa.and_(events.c.notify, ~receipt)


def unread_count(db, actor):
    events = accessible_events(db, actor)
    return db.scalar(
        sa.select(sa.func.count()).select_from(events).where(unread_expression(events, actor))
    )


def threads(db, settings, actor, unread_only=False, offset=0, limit=50):
    events = accessible_events(db, actor)
    partition = [events.c.family, events.c.request_id]
    ranked = sa.select(
        events,
        sa.func.row_number()
        .over(partition_by=partition, order_by=events.c.sequence.desc())
        .label("position"),
        sa.func.sum(sa.case((unread_expression(events, actor), 1), else_=0))
        .over(partition_by=partition)
        .label("unread_count"),
    ).subquery("inbox_threads")
    author = aliased(User)
    requester = aliased(User)
    query = (
        sa.select(
            ranked,
            Project.name.label("project_name"),
            author.display_name.label("author_name"),
            requester.display_name.label("requester_name"),
        )
        .select_from(ranked)
        .outerjoin(Project, Project.id == ranked.c.project_id)
        .join(author, author.id == ranked.c.author_id)
        .join(requester, requester.id == ranked.c.requester_id)
        .where(ranked.c.position == 1)
    )
    if unread_only:
        query = query.where(ranked.c.unread_count > 0)
    records = list(
        db.execute(
            query.order_by(ranked.c.occurred_at.desc(), ranked.c.event_id.desc())
            .offset(offset)
            .limit(limit + 1)
        ).mappings()
    )
    items = []
    for record in records[:limit]:
        items.append(
            {
                "id": str(record["request_id"]),
                "family": record["family"],
                "request_kind": record["request_kind"],
                "title": record["title"],
                "status": record["current_status"],
                "project_name": record["project_name"],
                "requester_name": record["requester_name"],
                "author_name": record["author_name"],
                "updated_at": record["occurred_at"].isoformat(),
                "kind": record["kind"],
                "preview": settings.decrypt(record["body_encrypted"])[:200]
                if record["body_encrypted"]
                else None,
                "unread_count": record["unread_count"],
            }
        )
    return {"items": items, "has_more": len(records) > limit}


def mark_read(db, actor, row, event_ids):
    ids = set(event_ids)
    update_ids = ids - {row.id}
    valid = (
        set(
            db.scalars(
                sa.select(RequestUpdate.id).where(target(row), RequestUpdate.id.in_(update_ids))
            )
        )
        if update_ids
        else set()
    )
    if valid != update_ids:
        raise AuthError("invalid_request", 422)
    values = []
    for event_id in ids:
        values.append(
            {
                "id": uuid.uuid4(),
                "user_id": actor.id,
                "update_id": event_id if event_id != row.id else None,
                "reimbursement_id": row.id
                if event_id == row.id and isinstance(row, ReimbursementRequest)
                else None,
                "signature_id": row.id
                if event_id == row.id and isinstance(row, SignatureRequest)
                else None,
            }
        )
    db.execute(insert(RequestRead).values(values).on_conflict_do_nothing())
