import uuid

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.accounting.models import ApprovalPolicy, JournalEntry, Project, User
from app.approvals.models import ApprovalDecision, RequestWorkflow, WorkflowApprover
from app.auth.models import Role
from app.request_updates.models import RequestUpdate
from tests.test_auth import create_user, send, sign_in
from tests.test_auth import settings as settings
from tests.test_projects import project_client as project_client
from tests.test_reimbursements import payload, submit, transfer_payload
from tests.test_reimbursements import workspace as workspace
from tests.test_signatures import payload as signature_payload
from tests.test_signatures import submit as signature_submit


@pytest.fixture(params=["REIMBURSEMENT", "TRANSFER", "SIGNATURE"])
def approval_case(workspace, db_engine, request):
    client, store, admin, owner, owner_email, project = workspace
    first, first_email = create_user(db_engine, [Role.PROJECT_MANAGER])
    second, second_email = create_user(db_engine, [Role.PROJECT_MANAGER])
    accountant, accountant_email = create_user(db_engine, [Role.ACCOUNTANT])
    with Session(db_engine) as db:
        admin_email = db.get(User, admin).email
        current = db.get(Project, project)
        current.approvers = [db.get(User, first), db.get(User, second)]
        current.approval_policy = ApprovalPolicy.ALL
        db.commit()
    return {
        "client": client,
        "store": store,
        "admin": admin,
        "admin_email": admin_email,
        "owner": owner,
        "owner_email": owner_email,
        "first": first,
        "first_email": first_email,
        "second": second,
        "second_email": second_email,
        "accountant": accountant,
        "accountant_email": accountant_email,
        "project": project,
        "kind": request.param,
    }


def create(case):
    client = case["client"]
    sign_in(client, case["owner_email"])
    if case["kind"] == "SIGNATURE":
        response = signature_submit(client, signature_payload(case["project"]))
        prefix = "/signature-requests/"
    else:
        body = (
            transfer_payload(case["project"])
            if case["kind"] == "TRANSFER"
            else payload(case["project"])
        )
        response = submit(client, body)
        prefix = "/reimbursements/"
    assert response.status_code == 201, response.text
    record = response.json()
    return prefix + record["id"], record


def decision(client, path, choice="ACCEPT", reason="", **changes):
    return send(
        client,
        path + "/approval",
        {"client_token": str(uuid.uuid4()), "decision": choice, "reason": reason, **changes},
    )


def unread(client):
    response = client.get("/api/messages/unread")
    assert response.status_code == 200, response.text
    return response.json()["unread_count"]


def test_all_quorum_routes_only_after_every_approver_accepts(approval_case, db_engine):
    case = approval_case
    client = case["client"]
    path, record = create(case)
    assert record["status"] == "IN_REVIEW"
    assert unread(client) == 0
    sign_in(client, case["accountant_email"])
    assert unread(client) == 0 and client.get("/api/messages").json()["items"] == []
    sign_in(client, case["first_email"])
    assert unread(client) == 1
    assert client.get("/api/projects").json() == []
    detail = client.get("/api" + path).json()
    assert detail["description"]
    if detail.get("attachment_url"):
        assert client.get(detail["attachment_url"]).status_code == 200
    timeline = client.get("/api" + path + "/messages").json()
    assert timeline["workflow"]["can_decide"] and timeline["workflow"]["policy"] == "ALL"
    accepted = decision(client, path)
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["workflow"]["status"] == "IN_REVIEW"
    assert unread(client) == 0
    sign_in(client, case["second_email"])
    assert unread(client) == 1
    accepted = decision(client, path)
    assert accepted.status_code == 201 and accepted.json()["workflow"]["status"] == "IN_PROGRESS"
    sign_in(
        client, case["accountant_email"] if case["kind"] != "SIGNATURE" else case["admin_email"]
    )
    assert unread(client) == 1
    assert client.get("/api/messages").json()["items"][0]["status"] == "IN_PROGRESS"
    assert not client.get("/api" + path + "/messages").json()["workflow"]["can_decide"]
    sign_in(
        client, case["admin_email"] if case["kind"] != "SIGNATURE" else case["accountant_email"]
    )
    assert unread(client) == 0
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(JournalEntry)) == 0
        assert (
            db.scalar(
                select(func.count())
                .select_from(RequestUpdate)
                .where(RequestUpdate.kind == "ROUTED")
            )
            == 1
        )


def test_any_quorum_finishes_after_one_acceptance_and_prevents_late_decisions(
    approval_case, db_engine
):
    case = approval_case
    client = case["client"]
    with Session(db_engine) as db:
        db.get(Project, case["project"]).approval_policy = ApprovalPolicy.ANY
        db.commit()
    path, _ = create(case)
    sign_in(client, case["first_email"])
    token = str(uuid.uuid4())
    accepted = decision(client, path, client_token=token)
    assert accepted.status_code == 201 and accepted.json()["workflow"]["status"] == "IN_PROGRESS"
    retry = decision(client, path, client_token=token)
    assert retry.status_code == 200 and retry.json()["id"] == accepted.json()["id"]
    assert decision(client, path, "REJECT", "Changed choice", client_token=token).status_code == 409
    sign_in(client, case["second_email"])
    assert unread(client) == 0
    assert not client.get("/api" + path + "/messages").json()["workflow"]["can_decide"]
    assert decision(client, path, "REJECT", "Too late").status_code == 409


@pytest.mark.parametrize("policy", [ApprovalPolicy.ALL, ApprovalPolicy.ANY])
def test_submitting_approver_is_automatically_accepted_without_an_approval_notification(
    approval_case, db_engine, policy
):
    case = approval_case
    client = case["client"]
    with Session(db_engine) as db:
        project = db.get(Project, case["project"])
        project.approval_policy = policy
        project.approvers = [db.get(User, case["owner"]), db.get(User, case["first"])]
        db.commit()
    path, record = create(case)
    expected = "IN_PROGRESS" if policy == ApprovalPolicy.ANY else "IN_REVIEW"
    assert record["status"] == expected and unread(client) == 0
    timeline = client.get("/api" + path + "/messages").json()
    assert not timeline["workflow"]["can_decide"]
    auto = [event for event in timeline["events"] if event["kind"] == "DECISION"]
    assert len(auto) == 1 and auto[0]["automatic"] and auto[0]["decision"] == "ACCEPT"
    sign_in(client, case["first_email"])
    assert unread(client) == (1 if policy == ApprovalPolicy.ALL else 0)


def test_rejection_closes_request_notifies_owner_with_reason_and_cancels_pending_prompts(
    approval_case, db_engine
):
    case = approval_case
    client = case["client"]
    path, record = create(case)
    sign_in(client, case["first_email"])
    assert decision(client, path, "REJECT").status_code == 422
    reason = "Nie dotyczy projektu. Proszę wyjaśnić cel wydatku."
    rejected = decision(client, path, "REJECT", reason)
    assert rejected.status_code == 201 and rejected.json()["workflow"]["status"] == "CLOSED"
    sign_in(client, case["owner_email"])
    assert unread(client) == 1
    assert client.get("/api" + path).json()["status"] == "CLOSED"
    events = client.get("/api" + path + "/messages").json()["events"]
    assert events[-1]["kind"] == "DECISION" and events[-1]["body"] == reason
    sign_in(client, case["second_email"])
    assert unread(client) == 0 and decision(client, path).status_code == 409
    with Session(db_engine) as db:
        choice = db.scalar(select(ApprovalDecision))
        assert reason not in choice.reason_encrypted
        assert (
            db.scalar(
                select(func.count())
                .select_from(RequestUpdate)
                .where(RequestUpdate.kind == "ROUTED")
            )
            == 0
        )


def test_only_snapshot_approvers_can_decide_and_project_edits_do_not_change_quorum(
    approval_case, db_engine
):
    case = approval_case
    client = case["client"]
    path, _ = create(case)
    sign_in(client, case["admin_email"])
    assert decision(client, path).status_code == 403
    with Session(db_engine) as db:
        project = db.get(Project, case["project"])
        project.approval_policy = ApprovalPolicy.ANY
        project.approvers = [db.get(User, case["admin"])]
        db.commit()
    sign_in(client, case["first_email"])
    assert decision(client, path).json()["workflow"]["status"] == "IN_REVIEW"
    sign_in(client, case["second_email"])
    assert decision(client, path).json()["workflow"]["status"] == "IN_PROGRESS"


def test_manual_status_updates_and_unauthorized_replies_cannot_bypass_approvals(approval_case):
    case = approval_case
    client = case["client"]
    path, record = create(case)
    sign_in(client, case["accountant_email"])
    assert send(
        client,
        path + "/status",
        {
            "client_token": str(uuid.uuid4()),
            "expected_version": record["id"],
            "status": "IN_REVIEW",
        },
    ).status_code in (404, 409)
    assert send(
        client,
        path + "/messages",
        {"client_token": str(uuid.uuid4()), "body": "Cannot process before approval"},
    ).status_code in (403, 404)
    sign_in(client, case["first_email"])
    assert (
        send(
            client,
            path + "/messages",
            {"client_token": str(uuid.uuid4()), "body": "Approver is not the processing role"},
        ).status_code
        == 403
    )


def test_general_budget_is_any_active_admin_and_self_approval_routes_immediately(
    project_client, db_engine
):
    client, _, admin = project_client
    other, other_email = create_user(db_engine, [Role.ADMIN])
    owner, owner_email = create_user(db_engine, [Role.ACCOUNTANT])
    sign_in(client, owner_email)
    response = submit(client, transfer_payload())
    assert response.status_code == 201 and response.json()["status"] == "IN_REVIEW"
    path = "/reimbursements/" + response.json()["id"]
    sign_in(client, other_email)
    assert unread(client) == 1
    assert decision(client, path).json()["workflow"]["status"] == "IN_PROGRESS"
    sign_in(client, owner_email)
    assert unread(client) > 0
    sign_in(client, other_email)
    signature = signature_submit(client, signature_payload())
    assert signature.status_code == 201 and signature.json()["status"] == "IN_PROGRESS"


def test_approval_decisions_and_snapshots_cannot_be_rewritten(approval_case, db_engine):
    case = approval_case
    client = case["client"]
    path, _ = create(case)
    sign_in(client, case["first_email"])
    record = decision(client, path).json()
    with Session(db_engine) as db:
        for statement in (
            update(ApprovalDecision)
            .where(ApprovalDecision.id == uuid.UUID(record["id"]))
            .values(decision="REJECT"),
            delete(WorkflowApprover),
            delete(RequestWorkflow),
        ):
            with pytest.raises(DBAPIError, match="cannot be rewritten"):
                db.execute(statement)
            db.rollback()


@pytest.mark.parametrize("policy", [ApprovalPolicy.ALL, ApprovalPolicy.ANY])
def test_concurrent_decisions_route_once_and_never_advance_without_quorum(
    approval_case, db_engine, policy
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from fastapi.testclient import TestClient

    from tests.test_auth import ORIGIN

    case = approval_case
    with Session(db_engine) as db:
        db.get(Project, case["project"]).approval_policy = policy
        db.commit()
    path, _ = create(case)
    barrier = Barrier(2)

    def accept(email):
        with TestClient(case["client"].app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
            sign_in(client, email)
            barrier.wait(timeout=10)
            return decision(client, path).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(accept, [case["first_email"], case["second_email"]]))
    assert results == ([201, 201] if policy == ApprovalPolicy.ALL else [201, 409])
    with Session(db_engine) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(RequestUpdate)
                .where(RequestUpdate.kind == "ROUTED")
            )
            == 1
        )
        assert db.scalar(select(func.count()).select_from(ApprovalDecision)) == (
            2 if policy == ApprovalPolicy.ALL else 1
        )


def test_general_approval_queue_follows_current_admin_roles_without_leaking_to_demoted_admins(
    project_client, db_engine
):
    from app.auth.models import UserRole

    client, _, old_admin = project_client
    owner, owner_email = create_user(db_engine, [Role.ACCOUNTANT])
    _, fallback_email = create_user(db_engine, [Role.ADMIN])
    sign_in(client, owner_email)
    submitted = submit(client, transfer_payload())
    path = "/reimbursements/" + submitted.json()["id"]
    newcomer, new_email = create_user(db_engine, [Role.ADMIN])
    with Session(db_engine) as db:
        old_email = db.get(User, old_admin).email
        db.execute(
            delete(UserRole).where(UserRole.user_id == old_admin, UserRole.role == Role.ADMIN)
        )
        db.add(UserRole(user_id=old_admin, role=Role.PROJECT_MANAGER))
        db.commit()
    sign_in(client, old_email)
    assert client.get("/api/messages").json()["items"] == []
    assert client.get("/api" + path).status_code == 404
    sign_in(client, new_email)
    assert unread(client) == 1
    assert client.get("/api" + path + "/messages").json()["workflow"]["can_decide"]
    assert decision(client, path).json()["workflow"]["status"] == "IN_PROGRESS"
