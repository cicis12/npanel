import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.accounting.models import JournalEntry, User
from app.auth.models import AuthAudit, Role
from app.request_updates.models import RequestUpdate
from tests.test_auth import create_user, send, sign_in
from tests.test_auth import settings as settings
from tests.test_projects import project_client as project_client
from tests.test_reimbursements import payload as financial_payload
from tests.test_reimbursements import submit as submit_financial
from tests.test_reimbursements import transfer_payload
from tests.test_reimbursements import workspace as workspace
from tests.test_signatures import payload as signature_payload
from tests.test_signatures import submit as submit_signature


@pytest.fixture(params=["REIMBURSEMENT", "TRANSFER", "SIGNATURE"])
def request_case(workspace, db_engine, request):
    client, store, admin, manager, email, project = workspace
    sign_in(client, email)
    if request.param == "SIGNATURE":
        response = submit_signature(client, signature_payload(project))
        prefix = "/signature-requests/"
    else:
        body = (
            transfer_payload(project) if request.param == "TRANSFER" else financial_payload(project)
        )
        response = submit_financial(client, body)
        prefix = "/reimbursements/"
    assert response.status_code == 201, response.text
    with Session(db_engine) as db:
        admin_email = db.get(User, admin).email
    record = response.json()
    return client, admin, manager, email, admin_email, prefix + record["id"], record


def approve(client, path, **changes):
    return send(
        client,
        path + "/approval",
        {"client_token": str(uuid.uuid4()), "decision": "ACCEPT", "reason": "", **changes},
    )


def reply(client, path, text="Please provide a clearer document.", **changes):
    return send(
        client, path + "/messages", {"client_token": str(uuid.uuid4()), "body": text, **changes}
    )


def test_submission_success_and_approval_status_survive_reload(request_case):
    client, _, _, _, _, path, record = request_case
    timeline = client.get("/api" + path + "/messages").json()
    assert timeline["status"] == "IN_REVIEW"
    assert [event["kind"] for event in timeline["events"]] == ["SUBMITTED", "WORKFLOW"]
    assert timeline["events"][0]["created_at"] == record["created_at"]
    assert not timeline["workflow"]["can_decide"]
    assert timeline["allowed_statuses"] == []
    assert client.get("/api" + path + "/messages").json() == timeline


def test_processing_reply_and_approval_history_reach_owner_and_remain_encrypted(
    request_case, db_engine
):
    client, admin, manager, email, admin_email, path, record = request_case
    sign_in(client, admin_email)
    assert approve(client, path).status_code == 201
    text = "Proszę o wyjaśnienie.\n<script>untrusted text</script>"
    assert reply(client, path, text).status_code == 201
    sign_in(client, email)
    timeline = client.get("/api" + path + "/messages").json()
    assert timeline["status"] == "IN_PROGRESS"
    assert [event["kind"] for event in timeline["events"]] == [
        "SUBMITTED",
        "WORKFLOW",
        "DECISION",
        "ROUTED",
        "MESSAGE",
    ]
    assert timeline["events"][-1]["body"] == text
    with Session(db_engine) as db:
        event = db.scalar(select(RequestUpdate).where(RequestUpdate.kind == "MESSAGE"))
        assert text not in event.body_encrypted and event.author_id == admin
        assert db.scalar(select(func.count()).select_from(JournalEntry)) == 0
        audit = db.scalar(select(AuthAudit).where(AuthAudit.event == "request_reply_sent"))
        assert audit.target_id == manager and str(audit.reference_id) == record["id"]


def test_reply_requires_approved_processing_role_and_other_managers_cannot_read(
    request_case, db_engine
):
    client, _, _, _, admin_email, path, _ = request_case
    assert reply(client, path).status_code == 403
    sign_in(client, admin_email)
    assert reply(client, path).status_code == 403
    assert approve(client, path).status_code == 201
    assert reply(client, path).status_code == 201
    _, other_email = create_user(db_engine, [Role.PROJECT_MANAGER])
    sign_in(client, other_email)
    assert client.get("/api" + path + "/messages").status_code == 404
    assert reply(client, path).status_code == 404


def test_approval_and_reply_retries_are_idempotent(request_case):
    client, _, _, _, admin_email, path, _ = request_case
    sign_in(client, admin_email)
    token = str(uuid.uuid4())
    first = approve(client, path, client_token=token)
    retry = approve(client, path, client_token=token)
    assert first.status_code == 201 and retry.status_code == 200
    assert first.json()["id"] == retry.json()["id"]
    token = str(uuid.uuid4())
    first = reply(client, path, client_token=token)
    retry = reply(client, path, client_token=token)
    assert first.status_code == 201 and retry.status_code == 200
    assert first.json()["id"] == retry.json()["id"]
    assert reply(client, path, "Changed body", client_token=token).status_code == 409


def test_generic_status_controls_cannot_override_approval_payment_or_signing(request_case):
    client, _, _, _, admin_email, path, record = request_case
    sign_in(client, admin_email)
    for status in ("IN_REVIEW", "READY_FOR_APPROVAL", "REJECTED"):
        assert (
            send(
                client,
                path + "/status",
                {
                    "client_token": str(uuid.uuid4()),
                    "expected_version": record["id"],
                    "status": status,
                    "body": "Manual override",
                },
            ).status_code
            == 409
        )
    for status in ("PAID", "SIGNED", "APPROVED"):
        assert (
            send(
                client,
                path + "/status",
                {
                    "client_token": str(uuid.uuid4()),
                    "expected_version": record["id"],
                    "status": status,
                },
            ).status_code
            == 422
        )


def test_history_pagination_retains_each_event_and_current_status(request_case):
    client, _, _, _, admin_email, path, _ = request_case
    sign_in(client, admin_email)
    assert approve(client, path).status_code == 201
    for index in range(3):
        assert reply(client, path, f"Reply {index}").status_code == 201
    events = []
    offset = 0
    while True:
        page = client.get("/api" + path + f"/messages?limit=2&offset={offset}").json()
        assert page["status"] == "IN_PROGRESS"
        events.extend(page["events"])
        if not page["has_older"]:
            break
        offset += 2
    assert len({event["id"] for event in events}) == len(events) == 7
    assert len([event for event in events if event["kind"] == "SUBMITTED"]) == 1
    assert {event["body"] for event in events if event["kind"] == "MESSAGE"} == {
        "Reply 0",
        "Reply 1",
        "Reply 2",
    }


def test_reply_validation_csrf_and_preview_barrier(request_case):
    client, _, manager, _, admin_email, path, _ = request_case
    sign_in(client, admin_email)
    assert approve(client, path).status_code == 201
    assert reply(client, path, " ").status_code == 422
    assert reply(client, path, "x" * 5001).status_code == 422
    assert (
        client.post(
            "/api" + path + "/messages", json={"client_token": str(uuid.uuid4()), "body": "No CSRF"}
        ).status_code
        == 403
    )
    assert send(client, "/auth/preview", {"user_id": str(manager)}).status_code == 200
    assert reply(client, path).json()["detail"] == "preview_read_only"
    assert client.get("/api" + path + "/messages").status_code == 200


def test_message_and_approval_history_cannot_be_rewritten_or_removed(request_case, db_engine):
    client, _, _, _, admin_email, path, _ = request_case
    sign_in(client, admin_email)
    assert approve(client, path).status_code == 201
    event = reply(client, path).json()
    with Session(db_engine) as db:
        for statement in (
            update(RequestUpdate)
            .where(RequestUpdate.id == uuid.UUID(event["id"]))
            .values(kind="STATUS"),
            delete(RequestUpdate).where(RequestUpdate.id == uuid.UUID(event["id"])),
        ):
            with pytest.raises(DBAPIError, match="cannot be rewritten"):
                db.execute(statement)
            db.rollback()
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    with db_engine.connect() as connection:
        config.attributes["connection"] = connection
        with pytest.raises(DBAPIError, match="Cannot remove retained approval workflows"):
            command.downgrade(config, "0010")
        connection.rollback()
    assert client.get("/api" + path + "/messages").json()["status"] == "IN_PROGRESS"
