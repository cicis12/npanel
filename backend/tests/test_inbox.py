import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.models import Role
from app.request_updates.models import RequestRead
from tests.test_auth import create_user, send, sign_in
from tests.test_auth import settings as settings
from tests.test_projects import project_client as project_client
from tests.test_reimbursements import workspace as workspace
from tests.test_request_updates import approve, reply
from tests.test_request_updates import request_case as request_case


def count(client):
    response = client.get("/api/messages/unread")
    assert response.status_code == 200, response.text
    return response.json()["unread_count"]


def read(client, path, ids, **changes):
    return send(client, path + "/read", {"event_ids": ids, **changes})


def read_all(client, path):
    events = client.get("/api" + path + "/messages").json()["events"]
    return read(client, path, [event["id"] for event in events])


def test_inbox_routes_approval_prompt_only_to_required_approvers_and_listing_does_not_read(
    request_case, db_engine
):
    client, _, _, _, admin_email, path, record = request_case
    assert count(client) == 0
    assert client.get("/api/messages").json()["items"][0]["id"] == record["id"]
    sign_in(client, admin_email)
    assert count(client) == 1
    inbox = client.get("/api/messages?unread_only=true").json()
    assert len(inbox["items"]) == 1 and inbox["items"][0]["kind"] == "WORKFLOW"
    assert count(client) == 1
    _, other_email = create_user(db_engine, [Role.PROJECT_MANAGER])
    sign_in(client, other_email)
    assert client.get("/api/messages").json()["items"] == [] and count(client) == 0
    assert read(client, path, [record["id"]]).status_code == 404


def test_approval_routing_and_processing_reply_notify_owner_and_read_state_persists(request_case):
    client, _, _, email, admin_email, path, record = request_case
    sign_in(client, admin_email)
    assert approve(client, path).status_code == 201
    assert read_all(client, path).status_code == 200
    assert reply(client, path, "Accountant reply").status_code == 201
    assert count(client) == 0
    sign_in(client, email)
    assert count(client) == 3
    inbox = client.get("/api/messages").json()["items"]
    assert inbox[0]["status"] == "IN_PROGRESS" and inbox[0]["unread_count"] == 3
    assert read_all(client, path).status_code == 200
    assert read_all(client, path).status_code == 200
    assert count(client) == 0 and client.get("/api/messages?unread_only=true").json()["items"] == []
    sign_in(client, email)
    assert count(client) == 0


def test_per_user_receipts_do_not_acknowledge_messages_arriving_after_loading_history(
    request_case, db_engine
):
    client, _, owner, email, admin_email, path, _ = request_case
    sign_in(client, admin_email)
    assert approve(client, path).status_code == 201
    first = reply(client, path, "First reply").json()
    sign_in(client, email)
    displayed = client.get("/api" + path + "/messages").json()
    sign_in(client, admin_email)
    second = reply(client, path, "Arrived after history loaded").json()
    sign_in(client, email)
    assert read(client, path, [event["id"] for event in displayed["events"]]).status_code == 200
    assert count(client) == 1
    assert read(client, path, [first["id"]]).status_code == 200 and count(client) == 1
    assert read(client, path, [second["id"]]).status_code == 200 and count(client) == 0
    role = Role.ADMIN if path.startswith("/signature") else Role.ACCOUNTANT
    _, processor_email = create_user(db_engine, [role])
    sign_in(client, processor_email)
    assert count(client) == 1
    assert read_all(client, path).status_code == 200 and count(client) == 0
    with Session(db_engine) as db:
        assert (
            db.scalar(
                select(func.count()).select_from(RequestRead).where(RequestRead.user_id == owner)
            )
            == 6
        )


def test_read_validation_csrf_and_preview_barrier(request_case):
    client, _, manager, _, admin_email, path, record = request_case
    assert read(client, path, [str(uuid.uuid4())]).status_code == 422
    assert read(client, path, [record["id"]], user_id=str(manager)).status_code == 422
    assert read(client, path, []).status_code == 422
    assert (
        client.post("/api" + path + "/read", json={"event_ids": [record["id"]]}).status_code == 403
    )
    sign_in(client, admin_email)
    assert approve(client, path).status_code == 201
    assert reply(client, path).status_code == 201
    assert send(client, "/auth/preview", {"user_id": str(manager)}).status_code == 200
    assert count(client) == 3
    assert read(client, path, [record["id"]]).json()["detail"] == "preview_read_only"
    assert count(client) == 3


def test_processing_reply_preview_is_private_to_participants(request_case, db_engine):
    client, _, _, email, admin_email, path, _ = request_case
    sign_in(client, admin_email)
    assert approve(client, path).status_code == 201
    assert reply(client, path, "Sensitive private reply").status_code == 201
    sign_in(client, email)
    assert (
        client.get("/api/messages?limit=1").json()["items"][0]["preview"]
        == "Sensitive private reply"
    )
    _, other_email = create_user(db_engine, [Role.PROJECT_MANAGER])
    sign_in(client, other_email)
    result = client.get("/api/messages")
    assert "Sensitive" not in result.text and result.json()["items"] == []
    client.cookies.clear()
    assert client.get("/api/messages").status_code == 401
    assert client.get("/api/messages/unread").status_code == 401
