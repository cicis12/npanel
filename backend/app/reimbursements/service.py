import hashlib
import hmac
import json
import re
import uuid

from cryptography.fernet import Fernet
from sqlalchemy import or_, select

from app.accounting.models import Project, ProjectStatus, User
from app.approvals import service as approvals
from app.auth import service as auth
from app.auth.models import Role
from app.auth.security import AuthError
from app.reimbursements.models import ReimbursementApprover, ReimbursementRequest
from app.request_updates.service import current_status
from app.storage import MAX_DOCUMENT_BYTES


def can_account(db, actor):
    return bool(auth.roles(db, actor.id) & {Role.ADMIN, Role.ACCOUNTANT})


def authorize_submission(db, actor, project_id):
    if not auth.roles(db, actor.id) & {Role.ADMIN, Role.ACCOUNTANT, Role.PROJECT_MANAGER}:
        raise AuthError("forbidden", 403)
    if project_id is None:
        auth.require_accounting(db, actor)
        return None
    project = auth.require_project(db, actor, project_id)
    if project.status != ProjectStatus.ACTIVE:
        raise AuthError("project_not_active", 409)
    return project


def required_request(db, actor, request_id):
    row = db.get(ReimbursementRequest, request_id)
    if row is None or not approvals.can_read(db, actor, row):
        raise AuthError("reimbursement_not_found", 404)
    return row


def view(db, settings, row, *, details=False):
    project = db.get(Project, row.project_id) if row.project_id else None
    creator = db.get(User, row.requester_id)
    payout = json.loads(settings.decrypt(row.payout_encrypted)) if row.payout_encrypted else None
    destination = (
        (payout.get("phone") if row.payout_method == "BLIK" else payout.get("bank_account"))
        if payout
        else None
    )
    result = {
        "id": str(row.id),
        "project_id": str(row.project_id) if row.project_id else None,
        "project_name": project.name if project else None,
        "requester_name": creator.display_name,
        "requester_id": str(row.requester_id),
        "title": row.title,
        "amount": str(row.amount),
        "currency": row.currency,
        "status": current_status(db, row),
        "request_kind": row.request_kind,
        "payout_method": row.payout_method,
        "destination_hint": "••••" + destination[-4:] if destination else None,
        "evidence_kind": row.evidence_kind,
        "document_number": row.document_number,
        "created_at": row.created_at.isoformat(),
        "review_flags": row.review_flags,
    }
    if details:
        result.update(
            {
                "description": row.description,
                "paid_on": row.paid_on.isoformat() if row.paid_on else None,
                "personally_paid": row.personally_paid,
                "payout": payout,
                "document_date": row.document_date.isoformat(),
                "seller_name": row.seller_name,
                "seller_tax_id": row.seller_tax_id,
                "buyer_nip": row.buyer_nip,
                "document_gross_amount": str(row.document_gross_amount),
                "document_currency": row.document_currency,
                "ksef_number": row.ksef_number,
                "file_name": row.file_name,
                "file_size": row.file_size,
                "file_sha256": row.file_sha256,
                "attachment_url": f"/api/reimbursements/{row.id}/document"
                if row.file_object_key
                else None,
                "approval_policy": row.approval_policy,
                "approver_ids": [
                    str(value)
                    for value in db.scalars(
                        select(ReimbursementApprover.user_id).where(
                            ReimbursementApprover.request_id == row.id
                        )
                    )
                ],
            }
        )
    return result


def submit(db, settings, store, actor, body, upload):
    project = authorize_submission(db, actor, body.project_id)
    if (body.evidence_kind == "INVOICE_FILE") != (upload is not None):
        raise AuthError("invoice_file_required" if upload is None else "unexpected_attachment", 422)
    data = upload.file.read(MAX_DOCUMENT_BYTES + 1) if upload else None
    if upload and (not data or len(data) > MAX_DOCUMENT_BYTES):
        raise AuthError("document_too_large" if data else "empty_document", 413 if data else 422)
    file_hash = hashlib.sha256(data).hexdigest() if data is not None else None
    request_hash = settings.digest(
        "reimbursement:"
        + json.dumps(
            body.model_dump(
                mode="json",
                exclude={"client_token"}
                | ({"request_kind"} if body.request_kind == "REIMBURSEMENT" else set()),
            ),
            sort_keys=True,
        )
        + (file_hash or "")
    )
    existing = db.scalar(
        select(ReimbursementRequest).where(
            ReimbursementRequest.requester_id == actor.id,
            ReimbursementRequest.client_token == body.client_token,
        )
    )
    if existing:
        if not hmac.compare_digest(existing.request_hash, request_hash):
            raise AuthError("submission_changed", 409)
        return existing, False
    tax_id = re.sub(r"\W", "", body.seller_tax_id or body.seller_name).casefold()
    fingerprint = hashlib.sha256(
        json.dumps(
            [
                tax_id,
                body.document_number.casefold(),
                body.document_date.isoformat(),
                format(body.document_gross_amount.normalize(), "f"),
                body.document_currency,
            ]
        ).encode()
    ).hexdigest()
    flags = []
    duplicate = db.scalar(
        select(ReimbursementRequest.id)
        .where(
            or_(
                ReimbursementRequest.document_fingerprint == fingerprint,
                ReimbursementRequest.file_sha256 == file_hash if file_hash else False,
            )
        )
        .limit(1)
    )
    if duplicate:
        flags.append("POSSIBLE_DUPLICATE")
    if body.evidence_kind == "KSEF":
        flags.append("KSEF_LOOKUP_PENDING")
    if body.payout and body.payout.account_format == "OTHER" and body.payout.method == "TRANSFER":
        flags.append("INTERNATIONAL_DETAILS_REVIEW")
    if body.currency != body.document_currency:
        flags.append("CURRENCY_CONVERSION_REVIEW")
    elif body.amount > body.document_gross_amount:
        flags.append("CLAIM_ABOVE_DOCUMENT_TOTAL")
    if body.buyer_nip:
        flags.append("BUYER_IDENTITY_REVIEW")
    key = f"reimbursement-documents/{uuid.uuid4().hex}.bin" if data is not None else None
    filename = (
        re.sub(
            r"[\x00-\x1f\x7f]",
            "",
            (upload.filename or "invoice.bin").replace("\\", "/").split("/")[-1],
        )[:250]
        if upload
        else None
    )
    row = ReimbursementRequest(
        project_id=body.project_id,
        requester_id=actor.id,
        client_token=body.client_token,
        request_hash=request_hash,
        document_fingerprint=fingerprint,
        title=body.title,
        description=body.description,
        amount=body.amount,
        currency=body.currency,
        request_kind=body.request_kind,
        paid_on=body.paid_on,
        personally_paid=body.personally_paid,
        payout_method=body.payout.method if body.payout else None,
        payout_encrypted=settings.encrypt(body.payout.model_dump_json()) if body.payout else None,
        evidence_kind=body.evidence_kind,
        document_number=body.document_number,
        document_date=body.document_date,
        seller_name=body.seller_name,
        seller_tax_id=body.seller_tax_id,
        buyer_nip=body.buyer_nip,
        document_gross_amount=body.document_gross_amount,
        document_currency=body.document_currency,
        ksef_number=body.ksef_number,
        file_object_key=key,
        file_name=filename or ("invoice.bin" if upload else None),
        file_size=len(data) if data is not None else None,
        file_sha256=file_hash,
        review_flags=flags,
        approval_policy=project.approval_policy if project else None,
    )
    db.add(row)
    db.flush()
    if project:
        db.add_all(
            ReimbursementApprover(request_id=row.id, user_id=user.id) for user in project.approvers
        )
    if data is not None:
        encrypted = Fernet(settings.encryption_key.encode()).encrypt(data)
        db.info.setdefault("pending_documents", []).append(key)
        store.put(key, encrypted, "application/octet-stream")
    auth.audit(
        db,
        "transfer_submitted" if body.request_kind == "TRANSFER" else "reimbursement_submitted",
        actor,
        reference_id=row.id,
    )
    approvals.initialize(db, settings, row, actor)
    return row, True
