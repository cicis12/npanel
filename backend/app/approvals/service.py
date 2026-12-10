import hmac
import json
import uuid

import sqlalchemy as sa

from app.accounting.models import User
from app.approvals.models import (
    ApprovalDecision,
    RequestDelivery,
    RequestWorkflow,
    WorkflowApprover,
)
from app.auth import service as auth
from app.auth.models import Role, UserRole
from app.auth.security import AuthError
from app.reimbursements.models import ReimbursementApprover, ReimbursementRequest
from app.signatures.models import SignatureApprover, SignatureRequest


def workflow_for(db, row):
    field = (
        RequestWorkflow.signature_id
        if isinstance(row, SignatureRequest)
        else RequestWorkflow.reimbursement_id
    )
    return db.scalar(sa.select(RequestWorkflow).where(field == row.id))


def phase_sql(workflow=RequestWorkflow):
    return sa.func.request_workflow_phase(workflow.id)


def phase(db, workflow):
    return db.scalar(sa.select(phase_sql()).where(RequestWorkflow.id == workflow.id))


def approver_clause(model, actor_id):
    field = (
        RequestWorkflow.signature_id
        if model is SignatureRequest
        else RequestWorkflow.reimbursement_id
    )
    return sa.and_(
        model.project_id.is_not(None),
        sa.exists(
            sa.select(WorkflowApprover.user_id)
            .join(RequestWorkflow)
            .where(field == model.id, WorkflowApprover.user_id == actor_id)
            .correlate(model)
        ),
    )


def can_read(db, actor, row):
    roles = auth.roles(db, actor.id)
    if row.requester_id == actor.id or Role.ADMIN in roles:
        return True
    if isinstance(row, ReimbursementRequest) and Role.ACCOUNTANT in roles:
        return True
    workflow = workflow_for(db, row)
    return bool(row.project_id and workflow and db.get(WorkflowApprover, (workflow.id, actor.id)))


def can_process(db, actor, row, workflow=None):
    workflow = workflow or workflow_for(db, row)
    role = Role.ADMIN if isinstance(row, SignatureRequest) else Role.ACCOUNTANT
    return bool(
        workflow
        and phase(db, workflow) == "IN_PROGRESS"
        and bool(auth.roles(db, actor.id) & {Role.ADMIN, role})
    )


def describe(db, actor, row):
    workflow = workflow_for(db, row)
    if not workflow:
        return None
    status = phase(db, workflow)
    approvers = list(
        db.scalars(
            sa.select(User)
            .join(WorkflowApprover, WorkflowApprover.user_id == User.id)
            .where(WorkflowApprover.workflow_id == workflow.id)
            .order_by(User.display_name, User.id)
        )
    )
    decisions = {
        decision.approver_id: decision
        for decision in db.scalars(
            sa.select(ApprovalDecision).where(ApprovalDecision.workflow_id == workflow.id)
        )
    }
    if row.project_id is None:
        admins = set(
            db.scalars(
                sa.select(User.id).join(UserRole).where(UserRole.role == Role.ADMIN, User.is_active)
            )
        )
        approvers = list(
            db.scalars(
                sa.select(User)
                .where(User.id.in_(admins | set(decisions)))
                .order_by(User.display_name, User.id)
            )
        )
    return {
        "status": status,
        "policy": workflow.approval_policy,
        "can_decide": status == "IN_REVIEW"
        and (
            (row.project_id is None and Role.ADMIN in auth.roles(db, actor.id))
            or (row.project_id is not None and actor.id in {user.id for user in approvers})
        )
        and actor.id not in decisions,
        "can_reply": can_process(db, actor, row, workflow),
        "destination": "ADMIN" if isinstance(row, SignatureRequest) else "ACCOUNTANT",
        "approvers": [
            {
                "id": str(user.id),
                "name": user.display_name,
                "active": user.is_active,
                "decision": decisions[user.id].decision if user.id in decisions else None,
                "automatic": decisions[user.id].automatic if user.id in decisions else False,
            }
            for user in approvers
        ],
    }


def event(db, settings, row, actor_id, kind, status=None, decision_id=None, body=None):
    from app.request_updates.models import RequestUpdate

    values = {"signature_id" if isinstance(row, SignatureRequest) else "reimbursement_id": row.id}
    update = RequestUpdate(
        **values,
        author_id=actor_id,
        client_token=uuid.uuid4(),
        request_hash=settings.digest("workflow-event:" + uuid.uuid4().hex),
        kind=kind,
        status=status,
        decision_id=decision_id,
        body_encrypted=settings.encrypt(body) if body else None,
    )
    db.add(update)
    db.flush()
    return update


def deliver(db, update, purpose, *, user_id=None, role=None):
    db.add(RequestDelivery(update_id=update.id, user_id=user_id, role=role, purpose=purpose))


def route_processing(db, settings, row, actor_id):
    update = event(db, settings, row, actor_id, "ROUTED", "IN_PROGRESS")
    deliver(
        db,
        update,
        "PROCESSING",
        role="ADMIN" if isinstance(row, SignatureRequest) else "ACCOUNTANT",
    )
    deliver(db, update, "INFO", user_id=row.requester_id)
    auth.audit(db, "request_routed_for_processing", db.get(User, actor_id), reference_id=row.id)


def initialize(db, settings, row, actor):
    if row.project_id:
        model = SignatureApprover if isinstance(row, SignatureRequest) else ReimbursementApprover
        ids = list(db.scalars(sa.select(model.user_id).where(model.request_id == row.id)))
        policy = row.approval_policy or "ALL"
        active = set(db.scalars(sa.select(User.id).where(User.id.in_(ids), User.is_active)))
        if not active or (policy == "ALL" and len(active) != len(ids)):
            raise AuthError("approval_configuration_unavailable", 409)
    else:
        policy = "ANY"
        ids = list(
            db.scalars(
                sa.select(User.id).join(UserRole).where(UserRole.role == Role.ADMIN, User.is_active)
            )
        )
        if not ids:
            raise AuthError("approval_configuration_unavailable", 409)
    values = {"signature_id" if isinstance(row, SignatureRequest) else "reimbursement_id": row.id}
    workflow = RequestWorkflow(**values, approval_policy=policy)
    db.add(workflow)
    db.flush()
    db.add_all(WorkflowApprover(workflow_id=workflow.id, user_id=user_id) for user_id in ids)
    db.flush()
    initial = event(db, settings, row, actor.id, "WORKFLOW", "IN_REVIEW")
    if row.project_id is None:
        deliver(db, initial, "APPROVAL", role="ADMIN")
    else:
        for user_id in ids:
            if user_id != actor.id:
                deliver(db, initial, "APPROVAL", user_id=user_id)
    if actor.id in ids:
        choice = ApprovalDecision(
            workflow_id=workflow.id,
            approver_id=actor.id,
            decision="ACCEPT",
            automatic=True,
            client_token=uuid.uuid4(),
            request_hash=settings.digest("auto-accept:" + str(row.id)),
        )
        db.add(choice)
        db.flush()
        event(db, settings, row, actor.id, "DECISION", phase(db, workflow), decision_id=choice.id)
        auth.audit(db, "request_automatically_accepted", actor, reference_id=row.id)
        if phase(db, workflow) == "IN_PROGRESS":
            route_processing(db, settings, row, actor.id)
    return workflow


def decide(db, settings, actor, row, body):
    workflow = workflow_for(db, row)
    if not workflow:
        raise AuthError("forbidden", 403)
    if row.project_id is None:
        if Role.ADMIN not in auth.roles(db, actor.id):
            raise AuthError("forbidden", 403)
    elif not db.get(WorkflowApprover, (workflow.id, actor.id)):
        raise AuthError("forbidden", 403)
    digest = settings.digest(
        "approval:"
        + json.dumps(
            {
                "actor": str(actor.id),
                "data": body.model_dump(mode="json", exclude={"client_token"}),
            },
            sort_keys=True,
        )
    )
    existing = db.scalar(
        sa.select(ApprovalDecision).where(
            ApprovalDecision.workflow_id == workflow.id,
            ApprovalDecision.client_token == body.client_token,
        )
    )
    if existing:
        if not hmac.compare_digest(existing.request_hash, digest):
            raise AuthError("submission_changed", 409)
        return existing, False
    if phase(db, workflow) != "IN_REVIEW":
        raise AuthError("approval_already_resolved", 409)
    if db.scalar(
        sa.select(ApprovalDecision.id).where(
            ApprovalDecision.workflow_id == workflow.id, ApprovalDecision.approver_id == actor.id
        )
    ):
        raise AuthError("approval_already_decided", 409)
    if not db.get(WorkflowApprover, (workflow.id, actor.id)):
        db.add(WorkflowApprover(workflow_id=workflow.id, user_id=actor.id))
        db.flush()
    choice = ApprovalDecision(
        workflow_id=workflow.id,
        approver_id=actor.id,
        decision=body.decision,
        reason_encrypted=settings.encrypt(body.reason) if body.reason else None,
        automatic=False,
        client_token=body.client_token,
        request_hash=digest,
    )
    db.add(choice)
    db.flush()
    status = phase(db, workflow)
    update = event(db, settings, row, actor.id, "DECISION", status, decision_id=choice.id)
    deliver(db, update, "INFO", user_id=row.requester_id)
    if status == "IN_PROGRESS":
        route_processing(db, settings, row, actor.id)
    auth.audit(
        db,
        "request_accepted" if body.decision == "ACCEPT" else "request_rejected",
        actor,
        db.get(User, row.requester_id),
        reference_id=row.id,
    )
    return choice, True
