import hashlib
import hmac
import json
import re
import uuid

from cryptography.fernet import Fernet
from sqlalchemy import select

from app.accounting.models import Project, ProjectStatus, User
from app.approvals import service as approvals
from app.auth import service as auth
from app.auth.models import Role
from app.auth.security import AuthError
from app.request_updates.service import current_status
from app.signatures.models import SignatureApprover, SignatureRequest
from app.storage import MAX_DOCUMENT_BYTES


def can_review(db, actor):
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
    row = db.get(SignatureRequest, request_id)
    if row is None or not approvals.can_read(db, actor, row):
        raise AuthError("signature_request_not_found", 404)
    return row


def view(db, row, *, details=False):
    project = db.get(Project, row.project_id) if row.project_id else None
    creator = db.get(User, row.requester_id)
    result = {
        "id": str(row.id),
        "project_id": str(row.project_id) if row.project_id else None,
        "project_name": project.name if project else None,
        "requester_id": str(row.requester_id),
        "requester_name": creator.display_name,
        "title": row.title,
        "status": current_status(db, row),
        "file_name": row.file_name,
        "file_size": row.file_size,
        "created_at": row.created_at.isoformat(),
    }
    if details:
        result.update(
            {
                "description": row.description,
                "file_sha256": row.file_sha256,
                "attachment_url": f"/api/signature-requests/{row.id}/document",
                "approval_policy": row.approval_policy,
                "approver_ids": [
                    str(value)
                    for value in db.scalars(
                        select(SignatureApprover.user_id).where(
                            SignatureApprover.request_id == row.id
                        )
                    )
                ],
            }
        )
    return result


def submit(db, settings, store, actor, body, upload):
    project = authorize_submission(db, actor, body.project_id)
    if upload is None:
        raise AuthError("signature_file_required", 422)
    data = upload.file.read(MAX_DOCUMENT_BYTES + 1)
    if not data or len(data) > MAX_DOCUMENT_BYTES:
        raise AuthError("document_too_large" if data else "empty_document", 413 if data else 422)
    file_hash = hashlib.sha256(data).hexdigest()
    request_hash = settings.digest(
        "signature:"
        + json.dumps(body.model_dump(mode="json", exclude={"client_token"}), sort_keys=True)
        + file_hash
    )
    existing = db.scalar(
        select(SignatureRequest).where(
            SignatureRequest.requester_id == actor.id,
            SignatureRequest.client_token == body.client_token,
        )
    )
    if existing:
        if not hmac.compare_digest(existing.request_hash, request_hash):
            raise AuthError("submission_changed", 409)
        return existing, False
    key = f"signature-documents/{uuid.uuid4().hex}.bin"
    filename = re.sub(
        r"[\x00-\x1f\x7f]",
        "",
        (upload.filename or "document.bin").replace("\\", "/").split("/")[-1],
    )[:250]
    row = SignatureRequest(
        project_id=body.project_id,
        requester_id=actor.id,
        client_token=body.client_token,
        request_hash=request_hash,
        title=body.title,
        description=body.description,
        file_object_key=key,
        file_name=filename or "document.bin",
        file_size=len(data),
        file_sha256=file_hash,
        approval_policy=project.approval_policy if project else None,
    )
    db.add(row)
    db.flush()
    if project:
        db.add_all(
            SignatureApprover(request_id=row.id, user_id=user.id) for user in project.approvers
        )
    encrypted = Fernet(settings.encryption_key.encode()).encrypt(data)
    db.info.setdefault("pending_documents", []).append(key)
    store.put(key, encrypted, "application/octet-stream")
    auth.audit(db, "signature_request_submitted", actor, reference_id=row.id)
    approvals.initialize(db, settings, row, actor)
    return row, True
