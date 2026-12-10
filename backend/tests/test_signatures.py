import hashlib
import json
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.accounting.models import JournalEntry, Project, ProjectStatus, User
from app.auth.models import AuthAudit, ProjectMembership, Role
from app.auth.security import AuthError
from app.signatures.models import SignatureApprover, SignatureRequest
from app.storage import MAX_DOCUMENT_BYTES, FileObjectStore
from tests.test_auth import ORIGIN, create_user, send, sign_in
from tests.test_auth import settings as settings
from tests.test_projects import project_client as project_client
from tests.test_reimbursements import workspace as workspace

# Synthetic signed-looking bytes: these tests assert preservation, not signature validity.
DOCUMENT = b"%PDF-1.7\r\n/ByteRange [0 12 20 40] /Contents <deadbeef>\r\n%%EOF\n"


def payload(project_id=None, **changes):
    return {
        "client_token": str(uuid.uuid4()),
        "project_id": str(project_id) if project_id else None,
        "title": "Event agreement",
        "description": "Please countersign the supplier agreement for our MUN event.",
        **changes,
    }


def submit(client, body, content=DOCUMENT, filename="already-signed.pdf"):
    return client.post(
        "/api/signature-requests",
        data={"data": json.dumps(body)},
        files={"document": (filename, content, "application/octet-stream")}
        if content is not None
        else None,
        headers={"X-CSRF-Token": client.cookies.get("npanel_csrf", "")},
    )


def test_signed_original_is_retained_and_request_is_not_a_signing_action(workspace, db_engine):
    client, store, admin, manager, email, project = workspace
    sign_in(client, email)
    response = submit(client, payload(project))
    assert response.status_code == 201, response.text
    record = response.json()
    request_id = uuid.UUID(record["id"])
    assert record["status"] == "IN_REVIEW"
    with Session(db_engine) as db:
        row = db.get(SignatureRequest, request_id)
        assert row.requester_id == manager
        assert row.file_sha256 == hashlib.sha256(DOCUMENT).hexdigest()
        assert row.file_size == len(DOCUMENT)
        assert row.file_name == "already-signed.pdf"
        assert row.file_object_key.startswith("signature-documents/")
        assert store.data[row.file_object_key] != DOCUMENT
        assert DOCUMENT not in store.data[row.file_object_key]
        assert row.approval_policy == "ALL"
        assert db.get(SignatureApprover, (request_id, admin))
        assert db.scalar(select(func.count()).select_from(JournalEntry)) == 0
        audit = db.scalar(select(AuthAudit).where(AuthAudit.event == "signature_request_submitted"))
        assert audit.actor_id == manager and audit.reference_id == request_id
    detail = client.get(f"/api/signature-requests/{request_id}").json()
    assert detail["description"].startswith("Please countersign")
    assert detail["approver_ids"] == [str(admin)]
    assert client.get("/api/signature-requests").json()[0]["id"] == record["id"]
    document = client.get(detail["attachment_url"])
    assert document.content == DOCUMENT
    assert document.headers["content-type"] == "application/octet-stream"
    assert document.headers["content-disposition"].startswith("attachment;")
    assert document.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert document.headers["x-frame-options"] == "DENY"
    assert document.headers["cache-control"] == "no-store"
    assert document.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(
    "filename,source",
    [
        ("contract.xml", b'<?xml version="1.0"?><Signature>unchanged signed XML</Signature>'),
        ("contract.p7m", b"\x30\x82\x00\xffCMS signed container\r\n"),
        ("contract.asice", b"PK\x03\x04ASiC signed container\x00\xff"),
        ("../../untrusted.html", b"<html><script>window.pwned=true</script></html>"),
    ],
)
def test_any_file_type_is_downloaded_byte_for_byte_without_processing(
    project_client, filename, source
):
    client, _, _ = project_client
    response = submit(client, payload(), source, filename)
    assert response.status_code == 201, response.text
    detail = client.get(f"/api/signature-requests/{response.json()['id']}").json()
    document = client.get(detail["attachment_url"])
    assert document.content == source
    assert "../" not in document.headers["content-disposition"]
    assert document.headers["content-type"] == "application/octet-stream"


def test_scope_and_private_signature_read_rules_route_to_admins(workspace, db_engine):
    client, _, admin, manager, email, project = workspace
    sign_in(client, email)
    assert submit(client, payload()).status_code == 403
    assert submit(client, payload(uuid.uuid4())).status_code == 404
    record = submit(client, payload(project)).json()
    url = f"/api/signature-requests/{record['id']}"
    _, other_email = create_user(db_engine, [Role.PROJECT_MANAGER])
    sign_in(client, other_email)
    assert submit(client, payload(project)).status_code == 404
    assert client.get(url).status_code == client.get(url + "/document").status_code == 404
    assert client.get("/api/signature-requests").json() == []
    _, accountant_email = create_user(db_engine, [Role.ACCOUNTANT])
    sign_in(client, accountant_email)
    assert client.get(url).status_code == 404
    assert client.get(url + "/document").status_code == 404
    assert client.get("/api/signature-requests?scope=all").json() == []
    assert submit(client, payload()).status_code == 201
    with Session(db_engine) as db:
        admin_email = db.get(User, admin).email
    sign_in(client, admin_email)
    assert client.get(url).status_code == 200
    assert client.get(url + "/document").content == DOCUMENT
    assert len(client.get("/api/signature-requests?scope=general").json()) == 1
    assert len(client.get(f"/api/signature-requests?scope={project}").json()) == 1
    assert len(client.get("/api/signature-requests?scope=all").json()) == 2
    assert client.get("/api/signature-requests?scope=foundation").status_code == 422


def test_owner_retains_access_after_assignment_removal_but_cannot_submit_again(
    workspace, db_engine
):
    client, _, _, manager, email, project = workspace
    sign_in(client, email)
    record = submit(client, payload(project)).json()
    with Session(db_engine) as db:
        db.execute(delete(ProjectMembership).where(ProjectMembership.user_id == manager))
        db.commit()
    assert client.get(f"/api/signature-requests/{record['id']}/document").content == DOCUMENT
    assert submit(client, payload(project)).status_code == 404


def test_archived_projects_and_roleless_users_cannot_submit(workspace, db_engine):
    client, _, _, _, email, project = workspace
    with Session(db_engine) as db:
        db.get(Project, project).status = ProjectStatus.ARCHIVED
        db.commit()
    sign_in(client, email)
    assert submit(client, payload(project)).status_code == 409
    _, roleless = create_user(db_engine)
    sign_in(client, roleless)
    assert submit(client, payload()).status_code == 403


def test_auth_csrf_preview_and_auditing(workspace, db_engine):
    client, _, admin, manager, email, project = workspace
    assert (
        client.post("/api/signature-requests", data={"data": json.dumps(payload())}).status_code
        == 403
    )
    sign_in(client, email)
    record = submit(client, payload(project)).json()
    with Session(db_engine) as db:
        admin_email = db.get(User, admin).email
    sign_in(client, admin_email)
    assert send(client, "/auth/preview", {"user_id": str(manager)}).status_code == 200
    assert submit(client, payload(project)).json()["detail"] == "preview_read_only"
    assert client.get(f"/api/signature-requests/{record['id']}").status_code == 200
    with Session(db_engine) as db:
        event = db.scalar(select(AuthAudit).where(AuthAudit.event == "signature_request_accessed"))
        assert event.actor_id == admin and event.target_id == manager
    client.cookies.clear()
    assert client.get("/api/signature-requests").status_code == 401
    assert submit(client, payload()).status_code == 401


@pytest.mark.parametrize(
    "changes",
    [
        {"title": " "},
        {"description": ""},
        {"title": "x" * 251},
        {"description": "x" * 5001},
        {"requester_id": str(uuid.uuid4())},
    ],
)
def test_invalid_metadata_is_rejected(project_client, changes):
    client, store, _ = project_client
    assert submit(client, payload(**changes)).status_code == 422
    assert not store.data


def test_retry_is_idempotent_and_changed_document_cannot_reuse_token(project_client):
    client, store, _ = project_client
    body = payload()
    first = submit(client, body)
    second = submit(client, body)
    assert first.status_code == 201 and second.status_code == 200
    assert first.json()["id"] == second.json()["id"] and len(store.data) == 1
    assert submit(client, body, b"different bytes").status_code == 409
    assert submit(client, {**body, "title": "Different purpose"}).status_code == 409


def test_required_empty_and_oversized_files_are_rejected(project_client):
    client, store, _ = project_client
    assert submit(client, payload(), content=None).json()["detail"] == "signature_file_required"
    assert submit(client, payload(), content=b"").status_code == 422
    assert submit(client, payload(), content=b"x" * (MAX_DOCUMENT_BYTES + 1)).status_code == 413
    assert not store.data


def test_streamed_body_limit_cannot_be_bypassed(project_client):
    client, store, _ = project_client

    def body():
        yield (
            b'--BOUNDARY\r\nContent-Disposition: form-data; name="document"; '
            b'filename="large.bin"\r\n\r\n'
        )
        yield b"x" * (12 * 1024 * 1024)
        yield b"x" * (12 * 1024 * 1024)
        yield b"\r\n--BOUNDARY--\r\n"

    response = client.post(
        "/api/signature-requests",
        content=body(),
        headers={
            "Content-Type": "multipart/form-data; boundary=BOUNDARY",
            "X-CSRF-Token": client.cookies.get("npanel_csrf", ""),
        },
    )
    assert response.status_code == 413 and not store.data


def test_storage_failure_removes_original_and_rolls_back_request(project_client, db_engine):
    client, store, _ = project_client

    def fail(key, data, content_type):
        store.data[key] = data
        raise AuthError("storage_unavailable", 503)

    store.put = fail
    assert submit(client, payload()).status_code == 503
    assert not store.data and len(store.deleted) == 1
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(SignatureRequest)) == 0


def test_commit_failure_removes_original_and_corruption_is_detected(
    project_client, db_engine, monkeypatch
):
    client, store, _ = project_client
    commit = Session.commit

    def fail(db):
        if db.info.get("pending_documents"):
            raise RuntimeError("Simulated commit failure")
        return commit(db)

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", fail)
        with TestClient(
            client.app, base_url=ORIGIN, headers={"Origin": ORIGIN}, raise_server_exceptions=False
        ) as failing:
            failing.cookies.update(client.cookies)
            assert submit(failing, payload()).status_code == 500
    assert not store.data and len(store.deleted) == 1
    record = submit(client, payload()).json()
    key = next(iter(store.data))
    store.data[key] = b"corrupt"
    assert client.get(f"/api/signature-requests/{record['id']}/document").status_code == 503


def test_originals_and_approver_snapshots_are_immutable_and_downgrade_retains_them(
    workspace, db_engine
):
    client, _, _, _, email, project = workspace
    sign_in(client, email)
    record = submit(client, payload(project)).json()
    request_id = uuid.UUID(record["id"])
    with Session(db_engine) as db:
        for statement in (
            update(SignatureRequest)
            .where(SignatureRequest.id == request_id)
            .values(title="Changed"),
            delete(SignatureRequest).where(SignatureRequest.id == request_id),
            delete(SignatureApprover).where(SignatureApprover.request_id == request_id),
        ):
            with pytest.raises(DBAPIError, match="cannot be rewritten"):
                db.execute(statement)
            db.rollback()
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    with db_engine.connect() as connection:
        config.attributes["connection"] = connection
        with pytest.raises(DBAPIError, match="Cannot remove retained approval workflows"):
            command.downgrade(config, "0007")
        connection.rollback()
    assert client.get(f"/api/signature-requests/{request_id}/document").content == DOCUMENT


def test_local_store_supports_private_signature_documents_and_bounds_reads(tmp_path):
    key = "signature-documents/" + "a" * 32 + ".bin"
    store = FileObjectStore(tmp_path)
    store.put(key, b"encrypted original", "application/octet-stream")
    assert store.get(key) == b"encrypted original"
    assert (tmp_path / key).stat().st_mode & 0o777 == 0o600
    store.delete(key)
    with pytest.raises(AuthError) as error:
        store.get(key)
    assert error.value.code == "attachment_not_found"
