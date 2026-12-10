import json
import uuid
from datetime import date

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.accounting.models import JournalEntry, Project, User
from app.auth.models import AuthAudit, ProjectMembership, Role
from app.auth.security import AuthError
from app.reimbursements.models import ReimbursementApprover, ReimbursementRequest
from app.storage import MAX_DOCUMENT_BYTES
from tests.test_auth import create_user, send, sign_in
from tests.test_auth import settings as settings
from tests.test_projects import project_client as project_client

INVOICE = b"%PDF-1.7\noriginal invoice bytes\n"
ACCOUNT = "PL61109010140000071219812874"


def payload(project_id=None, **changes):
    return {
        "client_token": str(uuid.uuid4()),
        "project_id": str(project_id) if project_id else None,
        "title": "Materials for MUN",
        "description": "I bought the event materials personally.",
        "amount": "123.45",
        "currency": "PLN",
        "paid_on": "2026-12-04",
        "personally_paid": True,
        "payout": {
            "method": "TRANSFER",
            "beneficiary_name": "Jan Kowalski",
            "bank_account": ACCOUNT,
        },
        "evidence_kind": "INVOICE_FILE",
        "document_number": "FV/2026/12",
        "document_date": "2026-12-04",
        "seller_name": "Supplier",
        "seller_tax_id": "8567346215",
        "document_gross_amount": "123.45",
        "document_currency": "PLN",
        **changes,
    }


def submit(client, data, content=INVOICE, filename="invoice.pdf"):
    return client.post(
        "/api/reimbursements",
        data={"data": json.dumps(data)},
        files={"document": (filename, content, "application/octet-stream")}
        if content is not None
        else None,
        headers={"X-CSRF-Token": client.cookies.get("npanel_csrf", "")},
    )


@pytest.fixture
def workspace(project_client, db_engine):
    client, store, admin = project_client
    manager, email = create_user(db_engine, [Role.PROJECT_MANAGER])
    with Session(db_engine) as db:
        project = Project(
            code="REIMB",
            name="MUN",
            start_date=date(2026, 1, 1),
            main_admin_id=admin,
            created_by=admin,
            approvers=[db.get(User, admin)],
        )
        db.add(project)
        db.flush()
        db.add(ProjectMembership(user_id=manager, project_id=project.id))
        db.commit()
        project_id = project.id
    return client, store, admin, manager, email, project_id


def test_submission_retains_encrypted_original_and_payout_and_does_not_post(workspace, db_engine):
    client, store, admin, manager, email, project = workspace
    sign_in(client, email)
    result = submit(client, payload(project))
    assert result.status_code == 201, result.text
    record = result.json()
    request_id = uuid.UUID(record["id"])
    assert record["status"] == "IN_REVIEW" and "payout" not in record and ACCOUNT not in result.text
    with Session(db_engine) as db:
        row = db.get(ReimbursementRequest, request_id)
        assert ACCOUNT not in row.payout_encrypted and "Kowalski" not in row.payout_encrypted
        assert (
            store.data[row.file_object_key] != INVOICE
            and INVOICE not in store.data[row.file_object_key]
        )
        assert db.get(ReimbursementApprover, (request_id, admin))
        assert row.approval_policy == "ALL"
        assert db.scalar(select(func.count()).select_from(JournalEntry)) == 0
        assert (
            db.scalar(
                select(AuthAudit.reference_id).where(AuthAudit.event == "reimbursement_submitted")
            )
            == request_id
        )
    detail = client.get(f"/api/reimbursements/{request_id}").json()
    assert detail["payout"]["bank_account"] == ACCOUNT
    document = client.get(detail["attachment_url"])
    assert (
        document.content == INVOICE
        and document.headers["content-type"] == "application/octet-stream"
    )
    assert document.headers["content-disposition"].startswith("attachment;")
    assert document.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert document.headers["cache-control"] == "no-store"


def test_managers_cannot_submit_general_or_unassigned_projects(workspace, db_engine):
    client, _, admin, manager, email, project = workspace
    sign_in(client, email)
    assert submit(client, payload()).status_code == 403
    assert submit(client, payload(uuid.uuid4())).status_code == 404
    _, other_email = create_user(db_engine, [Role.PROJECT_MANAGER])
    sign_in(client, other_email)
    assert submit(client, payload(project)).status_code == 404


def test_only_owner_and_finance_can_read_private_claim_or_file(workspace, db_engine):
    client, _, admin, manager, email, project = workspace
    sign_in(client, email)
    record = submit(client, payload(project)).json()
    url = f"/api/reimbursements/{record['id']}"
    _, other_email = create_user(db_engine, [Role.PROJECT_MANAGER])
    sign_in(client, other_email)
    assert client.get(url).status_code == client.get(url + "/document").status_code == 404
    assert client.get("/api/reimbursements").json() == []
    _, accountant_email = create_user(db_engine, [Role.ACCOUNTANT])
    sign_in(client, accountant_email)
    assert client.get(url).status_code == 200
    assert client.get(url + "/document").content == INVOICE
    assert len(client.get("/api/reimbursements").json()) == 1
    assert submit(client, payload(document_number="GENERAL-2")).status_code == 201


def test_ksef_metadata_is_a_lookup_request_without_fake_document_download(project_client):
    client, store, admin = project_client
    result = submit(
        client,
        payload(evidence_kind="KSEF", ksef_number="8567346215-20261204-01006046A245-DC"),
        content=None,
    )
    assert result.status_code == 201, result.text
    assert "KSEF_LOOKUP_PENDING" in result.json()["review_flags"] and not store.data
    detail = client.get("/api/reimbursements/" + result.json()["id"]).json()
    assert detail["attachment_url"] is None
    assert client.get("/api/reimbursements/" + result.json()["id"] + "/document").status_code == 404


@pytest.mark.parametrize(
    "changes",
    [
        {"evidence_kind": "RECEIPT_NIP"},
        {"personally_paid": False},
        {"amount": 123.45},
        {"amount": "0"},
        {"currency": "ABC"},
        {"amount": "1.234"},
        {"paid_on": "2099-01-01"},
        {"document_date": "2099-01-01"},
        {
            "payout": {
                "method": "TRANSFER",
                "beneficiary_name": "Jan",
                "bank_account": "PL00109010140000071219812874",
            }
        },
        {"payout": {"method": "BLIK", "beneficiary_name": "Jan", "phone": "123"}},
    ],
)
def test_invalid_submissions_are_rejected_without_storage_or_records(
    project_client, db_engine, changes
):
    client, store, _ = project_client
    result = submit(client, payload(**changes))
    assert result.status_code == 422, result.text
    assert not store.data
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(ReimbursementRequest)) == 0


def test_blik_phone_normalization_pln_only_and_no_hidden_bank_destination(project_client):
    client, _, _ = project_client
    body = payload(
        payout={
            "method": "BLIK",
            "beneficiary_name": "Jan",
            "phone": "501 234 567",
            "bank_account": ACCOUNT,
        }
    )
    result = submit(client, body)
    assert result.status_code == 201, result.text
    detail = client.get("/api/reimbursements/" + result.json()["id"]).json()
    assert detail["payout"]["phone"] == "+48501234567" and detail["payout"]["bank_account"] is None
    body = payload(
        currency="EUR", payout={"method": "BLIK", "beneficiary_name": "Jan", "phone": "501234567"}
    )
    assert submit(client, body).json()["detail"] == "blik_pln_only"


def test_csrf_and_preview_write_barrier(workspace):
    client, _, admin, manager, email, project = workspace
    assert (
        client.post("/api/reimbursements", data={"data": json.dumps(payload())}).status_code == 403
    )
    assert send(client, "/auth/preview", {"user_id": str(manager)}).status_code == 200
    assert submit(client, payload(project)).json()["detail"] == "preview_read_only"


def test_retry_is_idempotent_and_changed_payload_cannot_reuse_token(project_client, db_engine):
    client, store, _ = project_client
    body = payload()
    first = submit(client, body)
    second = submit(client, body)
    assert first.status_code == 201 and second.status_code == 200
    assert first.json()["id"] == second.json()["id"] and len(store.data) == 1
    body["amount"] = "10.00"
    assert submit(client, body).status_code == 409
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(ReimbursementRequest)) == 1


def test_duplicate_document_is_flagged_even_when_requester_is_an_approver(project_client):
    client, _, _ = project_client
    assert submit(client, payload()).status_code == 201
    second = submit(client, payload())
    assert second.status_code == 201 and "POSSIBLE_DUPLICATE" in second.json()["review_flags"]
    assert second.json()["status"] == "IN_PROGRESS"


def test_any_file_format_is_kept_as_inert_download_not_rendered(project_client):
    client, _, _ = project_client
    source = b"<html><script>window.pwned=true</script></html>"
    result = submit(client, payload(), source, filename="../../invoice.html")
    assert result.status_code == 201
    response = client.get("/api/reimbursements/" + result.json()["id"] + "/document")
    assert (
        response.content == source
        and response.headers["content-type"] == "application/octet-stream"
    )
    assert (
        "attachment;" in response.headers["content-disposition"]
        and "../" not in response.headers["content-disposition"]
    )


def test_oversize_and_empty_document_rejected(project_client):
    client, store, _ = project_client
    assert submit(client, payload(), b"").status_code == 422
    assert submit(client, payload(), b"x" * (MAX_DOCUMENT_BYTES + 1)).status_code == 413
    assert not store.data


def test_storage_failure_rolls_back_request_and_cleans_object(project_client, db_engine):
    client, store, _ = project_client

    def fail(key, data, content_type):
        raise AuthError("storage_unavailable", 503)

    store.put = fail
    assert submit(client, payload()).status_code == 503
    assert len(store.deleted) == 1
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(ReimbursementRequest)) == 0


def test_submitted_original_cannot_be_rewritten(project_client, db_engine):
    client, _, _ = project_client
    record = submit(client, payload()).json()
    with Session(db_engine) as db:
        with pytest.raises(DBAPIError, match="cannot be rewritten"):
            db.execute(
                update(ReimbursementRequest)
                .where(ReimbursementRequest.id == uuid.UUID(record["id"]))
                .values(amount="1")
            )
        db.rollback()


def test_original_upload_removed_if_database_commit_fails(project_client, db_engine, monkeypatch):
    from fastapi.testclient import TestClient

    from tests.test_auth import ORIGIN

    client, store, _ = project_client
    commit = Session.commit

    def fail(db):
        if db.info.get("pending_documents"):
            raise RuntimeError("Simulated commit failure")
        return commit(db)

    monkeypatch.setattr(Session, "commit", fail)
    with TestClient(
        client.app, base_url=ORIGIN, headers={"Origin": ORIGIN}, raise_server_exceptions=False
    ) as failing:
        failing.cookies.update(client.cookies)
        assert submit(failing, payload()).status_code == 500
    assert not store.data and len(store.deleted) == 1
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(ReimbursementRequest)) == 0


def test_corrupted_encrypted_attachment_is_not_returned(project_client):
    client, store, _ = project_client
    result = submit(client, payload()).json()
    key = next(iter(store.data))
    store.data[key] = b"corrupt"
    response = client.get("/api/reimbursements/" + result["id"] + "/document")
    assert response.status_code == 503 and response.json()["detail"] == "attachment_unavailable"


def test_chunked_upload_cannot_bypass_body_size_limit(project_client):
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
        "/api/reimbursements",
        content=body(),
        headers={
            "Content-Type": "multipart/form-data; boundary=BOUNDARY",
            "X-CSRF-Token": client.cookies.get("npanel_csrf", ""),
        },
    )
    assert response.status_code == 413 and not store.data


def test_international_requests_capture_original_currency_and_bank_instructions(project_client):
    client, _, _ = project_client
    result = submit(
        client,
        payload(
            currency="EUR",
            document_currency="USD",
            payout={
                "method": "TRANSFER",
                "beneficiary_name": "Jan",
                "bank_account": "DE89370400440532013000",
            },
        ),
    )
    assert result.status_code == 201, result.text
    assert "CURRENCY_CONVERSION_REVIEW" in result.json()["review_flags"]
    second = submit(
        client,
        payload(
            payout={
                "method": "TRANSFER",
                "account_format": "OTHER",
                "beneficiary_name": "Jan",
                "bank_account": "123456789",
                "bank_country": "US",
                "bic": "BOFAUS3N",
                "international_details": "Bank routing instructions for accountant review.",
            }
        ),
    )
    assert second.status_code == 201, second.text
    assert "INTERNATIONAL_DETAILS_REVIEW" in second.json()["review_flags"]


def test_preview_read_audit_records_actual_admin_not_impersonated_requester(workspace, db_engine):
    client, _, admin, manager, email, project = workspace
    sign_in(client, email)
    record = submit(client, payload(project)).json()
    with Session(db_engine) as db:
        admin_email = db.get(User, admin).email
    sign_in(client, admin_email)
    assert send(client, "/auth/preview", {"user_id": str(manager)}).status_code == 200
    assert client.get("/api/reimbursements/" + record["id"]).status_code == 200
    with Session(db_engine) as db:
        event = db.scalar(
            select(AuthAudit).where(
                AuthAudit.event == "reimbursement_accessed",
                AuthAudit.reference_id == uuid.UUID(record["id"]),
            )
        )
        assert event.actor_id == admin and event.target_id == manager


def transfer_payload(project_id=None, **changes):
    body = payload(project_id, request_kind="TRANSFER")
    for key in ("paid_on", "personally_paid", "payout"):
        body.pop(key)
    return {**body, **changes}


def test_transfer_is_unpaid_separate_from_refund_and_does_not_post(workspace, db_engine):
    client, store, admin, manager, email, project = workspace
    sign_in(client, email)
    body = transfer_payload(project)
    response = submit(client, body)
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["request_kind"] == "TRANSFER"
    assert record["payout_method"] is None and record["destination_hint"] is None
    assert client.get("/api/reimbursements").json() == []
    assert [
        item["id"] for item in client.get("/api/reimbursements?request_kind=TRANSFER").json()
    ] == [record["id"]]
    detail = client.get(f"/api/reimbursements/{record['id']}").json()
    assert detail["payout"] is None and detail["paid_on"] is None
    assert detail["personally_paid"] is False
    assert client.get(detail["attachment_url"]).content == INVOICE
    with Session(db_engine) as db:
        row = db.get(ReimbursementRequest, uuid.UUID(record["id"]))
        assert row.payout_encrypted is None and row.paid_on is None
        assert db.get(ReimbursementApprover, (row.id, admin))
        assert db.scalar(select(func.count()).select_from(JournalEntry)) == 0
        assert (
            db.scalar(select(AuthAudit.reference_id).where(AuthAudit.event == "transfer_submitted"))
            == row.id
        )
    retry = submit(client, body)
    assert retry.status_code == 200 and retry.json()["id"] == record["id"]
    assert len(store.data) == 1
    changed_kind = payload(project, client_token=body["client_token"])
    assert submit(client, changed_kind).status_code == 409


@pytest.mark.parametrize(
    "changes",
    [
        {"personally_paid": True},
        {"paid_on": "2026-12-04"},
        {"payout": {"method": "TRANSFER", "beneficiary_name": "Jan", "bank_account": ACCOUNT}},
        {"request_kind": "INVALID"},
    ],
)
def test_transfer_cannot_claim_personal_payment_or_supply_refund_destination(
    project_client, changes
):
    client, store, _ = project_client
    assert submit(client, transfer_payload(**changes)).status_code == 422
    assert not store.data


def test_transfer_scope_privacy_preview_and_ksef(workspace, db_engine):
    client, store, admin, manager, email, project = workspace
    sign_in(client, email)
    assert submit(client, transfer_payload()).status_code == 403
    assert submit(client, transfer_payload(uuid.uuid4())).status_code == 404
    result = submit(client, transfer_payload(project, evidence_kind="KSEF"), content=None)
    assert result.status_code == 201, result.text
    assert "KSEF_LOOKUP_PENDING" in result.json()["review_flags"]
    assert not store.data
    _, other_email = create_user(db_engine, [Role.PROJECT_MANAGER])
    sign_in(client, other_email)
    url = f"/api/reimbursements/{result.json()['id']}"
    assert client.get(url).status_code == 404
    assert client.get("/api/reimbursements?request_kind=TRANSFER").json() == []
    with Session(db_engine) as db:
        admin_email = db.get(User, admin).email
    sign_in(client, admin_email)
    assert client.get(url).status_code == 200
    assert submit(client, transfer_payload(evidence_kind="KSEF"), content=None).status_code == 201
    assert send(client, "/auth/preview", {"user_id": str(manager)}).status_code == 200
    assert submit(client, transfer_payload(project)).json()["detail"] == "preview_read_only"


def test_same_invoice_across_transfer_and_reimbursement_requires_duplicate_review(project_client):
    client, _, _ = project_client
    assert submit(client, payload()).status_code == 201
    result = submit(client, transfer_payload())
    assert result.status_code == 201
    assert "POSSIBLE_DUPLICATE" in result.json()["review_flags"]
    assert len(client.get("/api/reimbursements").json()) == 1
    assert len(client.get("/api/reimbursements?request_kind=TRANSFER").json()) == 1


def test_transfer_migration_preserves_existing_reimbursement_originals(project_client, db_engine):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    client, store, _ = project_client
    record = submit(client, payload()).json()
    request_id = uuid.UUID(record["id"])
    detail = client.get(f"/api/reimbursements/{request_id}").json()
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    with db_engine.connect() as connection:
        config.attributes["connection"] = connection
        with pytest.raises(DBAPIError, match="Cannot remove retained approval workflows"):
            command.downgrade(config, "0006")
        connection.rollback()
    restored = client.get(f"/api/reimbursements/{request_id}").json()
    assert restored == detail
    assert restored["request_kind"] == "REIMBURSEMENT"
    assert client.get(restored["attachment_url"]).content == INVOICE
    assert len(store.data) == 1
