import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.accounting.models import Project, User
from app.auth.models import (
    AccountToken,
    AuthAudit,
    AuthSession,
    ProjectMembership,
    RecoveryCode,
    Role,
    UserRole,
)
from app.auth.security import PASSWORDS, Settings, now
from app.main import create_app

PASSWORD = "a long test passphrase 2026"
HASH = PASSWORDS.hash(PASSWORD)
ORIGIN = "https://accounts.example.org"


@pytest.fixture
def settings():
    return Settings(ORIGIN, Fernet.generate_key().decode(), "test-pepper-" + "x" * 40)


@pytest.fixture
def client(db_engine, settings):
    with TestClient(
        create_app(settings, db_engine), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as client:
        yield client


def create_user(engine, roles=(), *, email=None, active=True):
    with Session(engine) as db:
        user = User(
            email=email or f"{uuid.uuid4().hex}@example.org",
            display_name="Test User",
            password_hash=HASH,
            is_active=active,
        )
        db.add(user)
        db.flush()
        user_id, user_email = user.id, user.email
        db.add_all([UserRole(user_id=user_id, role=role) for role in roles])
        db.commit()
        return user_id, user_email


def sign_in(client, email):
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response


def send(client, path, body=None, method="POST", **kwargs):
    headers = {"X-CSRF-Token": client.cookies.get("npanel_csrf", "")}
    return client.request(method, "/api" + path, json=body, headers=headers, **kwargs)


def invite(client, email="invited@example.org", roles=()):
    response = send(
        client,
        "/admin/users",
        {"email": email, "display_name": "Invited User", "roles": list(roles), "project_ids": []},
    )
    assert response.status_code == 201, response.text
    record = response.json()
    raw = urlsplit(record["activation_url"]).fragment.removeprefix("token=")
    return record["user"], raw


def enroll(client):
    setup = send(client, "/auth/totp/setup")
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    confirmation = send(client, "/auth/totp/confirm", {"code": pyotp.TOTP(secret).now()})
    assert confirmation.status_code == 200, confirmation.text
    return secret, confirmation.json()["recovery_codes"]


def test_secure_login_cookie_and_no_plaintext_session(client, db_engine, settings):
    user_id, email = create_user(db_engine)
    response = sign_in(client, email)
    cookie = response.headers.get_list("set-cookie")[0]
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=strict" in cookie
    raw = client.cookies.get(settings.cookie_name)
    with Session(db_engine) as db:
        session = db.scalar(select(AuthSession).where(AuthSession.user_id == user_id))
        assert session.token_hash == settings.digest(raw) and session.token_hash != raw
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert "password_hash" not in me.json() and "totp_secret" not in me.json()
    assert me.headers["cache-control"] == "no-store"


def test_csrf_and_origin_protection(client, db_engine):
    _, email = create_user(db_engine)
    sign_in(client, email)
    assert client.post("/api/auth/logout").status_code == 403
    response = client.post(
        "/api/auth/logout",
        headers={
            "Origin": "https://evil.example.org",
            "X-CSRF-Token": client.cookies.get("npanel_csrf"),
        },
    )
    assert response.status_code == 403
    assert send(client, "/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_login_errors_do_not_reveal_account_existence(client, db_engine):
    _, email = create_user(db_engine, active=False)
    disabled = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    missing = client.post(
        "/api/auth/login", json={"email": "missing@example.org", "password": PASSWORD}
    )
    assert disabled.status_code == missing.status_code == 401
    assert disabled.json() == missing.json() == {"detail": "invalid_credentials"}


def test_rate_limit_survives_failed_requests(client, db_engine):
    _, email = create_user(db_engine)
    for _ in range(10):
        result = client.post("/api/auth/login", json={"email": email, "password": "wrong"})
        assert result.status_code == 401
    result = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert result.status_code == 429 and result.headers["retry-after"] == "900"


def test_invitation_activation_and_replay(client, db_engine, settings):
    _, email = create_user(db_engine, [Role.ADMIN])
    sign_in(client, email)
    target, raw = invite(client, roles=[Role.ACCOUNTANT, Role.PROJECT_MANAGER])
    with Session(db_engine) as db:
        assert db.get(AccountToken, settings.digest(raw)).used_at is None
        assert db.get(User, uuid.UUID(target["id"])).password_hash is None
    result = client.post("/api/auth/activate", json={"token": raw, "password": PASSWORD})
    assert result.status_code == 200
    assert (
        client.post("/api/auth/activate", json={"token": raw, "password": PASSWORD}).status_code
        == 400
    )
    sign_in(client, target["email"])
    assert set(client.get("/api/auth/me").json()["roles"]) == {"ACCOUNTANT", "PROJECT_MANAGER"}
    with Session(db_engine) as db:
        assert db.get(User, uuid.UUID(target["id"])).password_hash.startswith("$argon2id$")


def test_invitation_expiry_and_disabled_pending_account(client, db_engine, settings):
    _, email = create_user(db_engine, [Role.ADMIN])
    sign_in(client, email)
    target, raw = invite(client)
    with Session(db_engine) as db:
        db.get(AccountToken, settings.digest(raw)).expires_at = now() - timedelta(seconds=1)
        db.commit()
    assert (
        client.post("/api/auth/activate", json={"token": raw, "password": PASSWORD}).status_code
        == 400
    )
    link = send(client, f"/admin/users/{target['id']}/reset-link").json()["activation_url"]
    raw = urlsplit(link).fragment.removeprefix("token=")
    result = send(
        client,
        f"/admin/users/{target['id']}/access",
        {"roles": [], "project_ids": [], "is_active": False},
        method="PUT",
    )
    assert result.status_code == 200
    assert (
        client.post("/api/auth/activate", json={"token": raw, "password": PASSWORD}).status_code
        == 400
    )


@pytest.mark.parametrize("roles", [[], [Role.ACCOUNTANT], [Role.PROJECT_MANAGER]])
def test_admin_endpoints_require_admin(client, db_engine, roles):
    _, email = create_user(db_engine, roles)
    sign_in(client, email)
    assert client.get("/api/admin/users").status_code == 403
    assert client.get("/api/admin/audit").status_code == 403
    result = send(
        client,
        "/admin/users",
        {"email": "no@example.org", "display_name": "No", "roles": ["ADMIN"]},
    )
    assert result.status_code == 403


def test_last_administrator_cannot_be_removed(client, db_engine):
    user_id, email = create_user(db_engine, [Role.ADMIN])
    sign_in(client, email)
    for active, roles in [(False, ["ADMIN"]), (True, [])]:
        result = send(
            client,
            f"/admin/users/{user_id}/access",
            {"roles": roles, "project_ids": [], "is_active": active},
            method="PUT",
        )
        assert result.status_code == 409 and result.json()["detail"] == "last_admin"
    assert client.get("/api/auth/me").json()["roles"] == ["ADMIN"]


def test_access_change_revokes_sessions(client, db_engine, settings):
    _, admin_email = create_user(db_engine, [Role.ADMIN])
    target_id, target_email = create_user(db_engine, [Role.ACCOUNTANT])
    sign_in(client, target_email)
    old_cookie = client.cookies.get(settings.cookie_name)
    sign_in(client, admin_email)
    result = send(
        client,
        f"/admin/users/{target_id}/access",
        {
            "roles": ["PROJECT_MANAGER"],
            "project_ids": [],
            "is_active": True,
        },
        method="PUT",
    )
    assert result.status_code == 200
    client.cookies.clear()
    client.cookies.set(settings.cookie_name, old_cookie)
    assert client.get("/api/auth/me").status_code == 401


def test_project_manager_scope_and_additive_roles(client, db_engine):
    user_id, email = create_user(db_engine, [Role.PROJECT_MANAGER])
    with Session(db_engine) as db:
        user = db.get(User, user_id)
        projects = [
            Project(
                code=f"MUN-{i}",
                name=f"MUN {i}",
                start_date=date(2026, 1, 1),
                main_admin_id=user_id,
                created_by=user_id,
                approvers=[user],
            )
            for i in range(3)
        ]
        db.add_all(projects)
        db.flush()
        ids = [project.id for project in projects]
        db.add_all([ProjectMembership(user_id=user_id, project_id=value) for value in ids[:2]])
        db.commit()
    sign_in(client, email)
    result = client.get("/api/projects").json()
    assert {row["id"] for row in result} == {str(value) for value in ids[:2]}
    assert client.get(f"/api/projects/{ids[2]}").status_code == 404
    with Session(db_engine) as db:
        db.add(UserRole(user_id=user_id, role=Role.ACCOUNTANT))
        db.commit()
    assert len(client.get("/api/projects").json()) == 3


def test_users_with_no_roles_or_projects_can_manage_own_security(client, db_engine):
    _, email = create_user(db_engine)
    sign_in(client, email)
    assert client.get("/api/projects").json() == []
    assert client.get("/api/auth/sessions").status_code == 200


def test_mfa_enrollment_encrypted_secrets_and_challenge_is_not_a_session(
    client, db_engine, settings
):
    user_id, email = create_user(db_engine)
    sign_in(client, email)
    secret, codes = enroll(client)
    assert len(codes) == 10
    with Session(db_engine) as db:
        user = db.get(User, user_id)
        assert user.totp_enabled and user.totp_secret != secret
        assert settings.decrypt(user.totp_secret) == secret
        assert codes[0] not in list(db.scalars(select(RecoveryCode.code_hash)))
    send(client, "/auth/logout")
    response = sign_in(client, email)
    challenge = response.json()["challenge"]
    assert response.json()["mfa_required"]
    client.cookies.clear()
    client.cookies.set(settings.cookie_name, challenge)
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.clear()
    complete = client.post("/api/auth/mfa", json={"challenge": challenge, "code": codes[0]})
    assert complete.status_code == 200
    assert (
        client.post("/api/auth/mfa", json={"challenge": challenge, "code": codes[1]}).status_code
        == 401
    )


def test_totp_replay_and_single_use_recovery_codes(client, db_engine):
    user_id, email = create_user(db_engine)
    sign_in(client, email)
    secret, codes = enroll(client)
    challenge = sign_in(client, email).json()["challenge"]
    with Session(db_engine) as db:
        enrolled_step = db.get(User, user_id).totp_last_step
    code = pyotp.TOTP(secret).at(enrolled_step * 30)
    # Enrollment consumed this time step; the exact same TOTP cannot be replayed for login.
    assert (
        client.post("/api/auth/mfa", json={"challenge": challenge, "code": code}).status_code == 401
    )
    assert (
        client.post("/api/auth/mfa", json={"challenge": challenge, "code": codes[0]}).status_code
        == 200
    )
    challenge = sign_in(client, email).json()["challenge"]
    assert (
        client.post("/api/auth/mfa", json={"challenge": challenge, "code": codes[0]}).status_code
        == 401
    )
    assert (
        client.post("/api/auth/mfa", json={"challenge": challenge, "code": codes[1]}).status_code
        == 200
    )


def test_next_totp_step_is_accepted(client, db_engine):
    user_id, email = create_user(db_engine)
    sign_in(client, email)
    secret, _ = enroll(client)
    # Reset replay counter to simulate enrollment in a previous time step.
    with Session(db_engine) as db:
        db.get(User, user_id).totp_last_step -= 2
        db.commit()
    challenge = sign_in(client, email).json()["challenge"]
    assert (
        client.post(
            "/api/auth/mfa", json={"challenge": challenge, "code": pyotp.TOTP(secret).now()}
        ).status_code
        == 200
    )


def test_password_reset_does_not_bypass_mfa(client, db_engine):
    _, admin_email = create_user(db_engine, [Role.ADMIN])
    target_id, target_email = create_user(db_engine)
    sign_in(client, target_email)
    _, codes = enroll(client)
    sign_in(client, admin_email)
    result = send(client, f"/admin/users/{target_id}/reset-link")
    raw = urlsplit(result.json()["activation_url"]).fragment.removeprefix("token=")
    assert (
        client.post("/api/auth/activate", json={"token": raw, "password": PASSWORD}).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/activate", json={"token": raw, "password": PASSWORD, "code": codes[0]}
        ).status_code
        == 200
    )


def test_password_change_rotates_cookie_and_revokes_old_sessions(client, db_engine, settings):
    _, email = create_user(db_engine)
    sign_in(client, email)
    previous = client.cookies.get(settings.cookie_name)
    result = send(
        client,
        "/auth/password",
        {"password": PASSWORD, "new_password": "a different long password"},
    )
    assert result.status_code == 200
    assert client.cookies.get(settings.cookie_name) != previous
    assert client.get("/api/auth/me").status_code == 200
    client.cookies.clear()
    client.cookies.set(settings.cookie_name, previous)
    assert client.get("/api/auth/me").status_code == 401


def test_password_change_cancels_pending_mfa_setup(client, db_engine):
    user_id, email = create_user(db_engine)
    sign_in(client, email)
    assert send(client, "/auth/totp/setup").status_code == 200
    result = send(
        client,
        "/auth/password",
        {"password": PASSWORD, "new_password": "a different long password"},
    )
    assert result.status_code == 200
    with Session(db_engine) as db:
        assert db.get(User, user_id).totp_pending_secret is None
        assert db.get(User, user_id).totp_pending_expires_at is None


def test_account_management_and_totp_work_after_confirmation_window(client, db_engine):
    _, email = create_user(db_engine, [Role.ADMIN])
    sign_in(client, email)
    with Session(db_engine) as db:
        db.execute(update(AuthSession).values(reauthenticated_at=now() - timedelta(minutes=6)))
        db.commit()
    result = send(
        client, "/admin/users", {"email": "invited@example.org", "display_name": "Invited"}
    )
    assert result.status_code == 201
    enroll(client)  # Both setup and confirmation work without password re-entry.


@pytest.mark.parametrize(
    "column,age", [("expires_at", timedelta(seconds=1)), ("last_seen_at", timedelta(minutes=31))]
)
def test_session_expiration(client, db_engine, column, age):
    _, email = create_user(db_engine)
    sign_in(client, email)
    with Session(db_engine) as db:
        db.execute(update(AuthSession).values(**{column: now() - age}))
        db.commit()
    assert client.get("/api/auth/me").status_code == 401


def test_cannot_revoke_someone_elses_session(client, db_engine):
    _, first = create_user(db_engine)
    _, second = create_user(db_engine)
    sign_in(client, first)
    session_id = client.get("/api/auth/sessions").json()[0]["id"]
    sign_in(client, second)
    assert send(client, f"/auth/sessions/{session_id}", method="DELETE").status_code == 404


def test_validation_never_echoes_secrets(client):
    response = client.post(
        "/api/auth/login", json={"email": "invalid", "password": "private-password"}
    )
    assert response.status_code == 422 and "private-password" not in response.text


def test_audit_is_append_only(client, db_engine):
    _, email = create_user(db_engine)
    sign_in(client, email)
    with Session(db_engine) as db:
        assert db.scalar(select(AuthAudit.id)) is not None
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text("DELETE FROM auth_audit"))


def test_two_factor_disable_requires_password_and_factor(client, db_engine):
    _, email = create_user(db_engine)
    sign_in(client, email)
    _, codes = enroll(client)
    assert send(client, "/auth/totp/disable", {"password": PASSWORD}).status_code == 401
    assert (
        send(client, "/auth/totp/disable", {"password": "bad", "code": codes[0]}).status_code == 401
    )
    assert (
        send(client, "/auth/totp/disable", {"password": PASSWORD, "code": codes[0]}).status_code
        == 200
    )
    assert client.get("/api/auth/me").json()["totp_enabled"] is False


def test_recovery_code_regeneration_invalidates_old_codes(client, db_engine):
    _, email = create_user(db_engine)
    sign_in(client, email)
    _, codes = enroll(client)
    result = send(client, "/auth/totp/recovery-codes", {"password": PASSWORD, "code": codes[0]})
    assert result.status_code == 200
    challenge = sign_in(client, email).json()["challenge"]
    assert (
        client.post("/api/auth/mfa", json={"challenge": challenge, "code": codes[1]}).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/mfa",
            json={"challenge": challenge, "code": result.json()["recovery_codes"][0]},
        ).status_code
        == 200
    )


def test_concurrent_recovery_code_consumption_is_single_use(db_engine, settings):
    user_id, email = create_user(db_engine)
    app = create_app(settings, db_engine)
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        sign_in(client, email)
        _, codes = enroll(client)
        challenges = [sign_in(client, email).json()["challenge"] for _ in range(2)]

    def consume(challenge):
        with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
            return client.post(
                "/api/auth/mfa", json={"challenge": challenge, "code": codes[0]}
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(consume, challenges)) == [200, 401]


def test_concurrent_self_demotion_keeps_an_administrator(db_engine, settings):
    identities = [create_user(db_engine, [Role.ADMIN]) for _ in range(2)]
    app = create_app(settings, db_engine)
    credentials = []
    for user_id, email in identities:
        with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
            sign_in(client, email)
            credentials.append(
                (
                    user_id,
                    client.cookies.get(settings.cookie_name),
                    client.cookies.get("npanel_csrf"),
                )
            )

    def demote(record):
        user_id, session_cookie, csrf = record
        with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
            client.cookies.set(settings.cookie_name, session_cookie)
            client.cookies.set("npanel_csrf", csrf)
            return send(
                client,
                f"/admin/users/{user_id}/access",
                {"roles": [], "project_ids": [], "is_active": True},
                method="PUT",
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(demote, credentials)) == [200, 409]
    with Session(db_engine) as db:
        assert len(list(db.scalars(select(UserRole).where(UserRole.role == Role.ADMIN)))) == 1


def test_api_works_with_restricted_runtime_grants(db_engine, settings):
    from tests.test_projects import MemoryStore

    role = "runtime_" + uuid.uuid4().hex
    admin_id, email = create_user(db_engine, [Role.ADMIN])
    with db_engine.begin() as connection:
        schema = connection.scalar(text("SELECT current_schema()"))
        can_create_roles = connection.scalar(
            text("SELECT rolsuper OR rolcreaterole FROM pg_roles WHERE rolname = current_user")
        )
        if not can_create_roles:
            pytest.skip("Runtime-grant verification requires a test DB role with CREATEROLE")
        connection.execute(
            text(f'CREATE ROLE "{role}" NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE')
        )
        grants = (Path(__file__).parents[1] / "deployment/runtime-grants.sql").read_text()
        grants = grants.replace("SCHEMA public", f'SCHEMA "{schema}"')
        grants = grants.replace(':"runtime_role"', f'"{role}"')
        connection.exec_driver_sql(grants)
    runtime = create_engine(
        db_engine.url, connect_args={"options": f"-csearch_path={schema} -crole={role}"}
    )
    try:
        with TestClient(
            create_app(settings, runtime, icon_store=MemoryStore()),
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
        ) as client:
            sign_in(client, email)
            assert client.get("/api/admin/users").status_code == 200
            target, _ = invite(client)
            assert target["email"] == "invited@example.org"
            created = client.post(
                "/api/admin/projects",
                data={
                    "data": json.dumps(
                        {
                            "code": "RUNTIME",
                            "name": "Runtime project",
                            "start_date": "2026-12-01",
                            "main_admin_id": str(admin_id),
                            "approver_ids": [str(admin_id)],
                        }
                    )
                },
                headers={"X-CSRF-Token": client.cookies.get("npanel_csrf", "")},
            )
            assert created.status_code == 201, created.text
            payload = {
                "code": "RUNTIME",
                "name": "Updated runtime project",
                "start_date": "2026-12-01",
                "main_admin_id": str(admin_id),
                "approver_ids": [str(admin_id)],
            }
            updated = client.put(
                f"/api/admin/projects/{created.json()['id']}",
                data={"data": json.dumps(payload)},
                headers={"X-CSRF-Token": client.cookies.get("npanel_csrf", "")},
            )
            assert updated.status_code == 200, updated.text
            from tests.test_reimbursements import payload

            reimbursement = client.post(
                "/api/reimbursements",
                data={"data": json.dumps(payload(evidence_kind="KSEF"))},
                headers={"X-CSRF-Token": client.cookies.get("npanel_csrf", "")},
            )
            assert reimbursement.status_code == 201, reimbursement.text
            assert client.get("/api/reimbursements").status_code == 200
            signature = client.post(
                "/api/signature-requests",
                data={
                    "data": json.dumps(
                        {
                            "client_token": str(uuid.uuid4()),
                            "project_id": created.json()["id"],
                            "title": "Runtime agreement",
                            "description": "Supplier agreement for signing.",
                        }
                    )
                },
                files={
                    "document": (
                        "agreement.p7m",
                        b"original signed container",
                        "application/octet-stream",
                    )
                },
                headers={"X-CSRF-Token": client.cookies.get("npanel_csrf", "")},
            )
            assert signature.status_code == 201, signature.text
            signature_id = signature.json()["id"]
            assert (
                client.get(f"/api/signature-requests/{signature_id}/document").content
                == b"original signed container"
            )
            for path, request_id in (
                ("/reimbursements", reimbursement.json()["id"]),
                ("/signature-requests", signature_id),
            ):
                reply = send(
                    client,
                    f"{path}/{request_id}/messages",
                    {
                        "client_token": str(uuid.uuid4()),
                        "body": "Runtime accountant reply",
                    },
                )
                assert reply.status_code == 201, reply.text
                status = send(
                    client,
                    f"{path}/{request_id}/status",
                    {
                        "client_token": str(uuid.uuid4()),
                        "status": "IN_REVIEW",
                        "expected_version": request_id,
                    },
                )
                assert status.status_code == 409, status.text
                timeline = client.get(f"/api{path}/{request_id}/messages").json()
                receipt = send(
                    client,
                    f"{path}/{request_id}/read",
                    {
                        "event_ids": [event["id"] for event in timeline["events"]],
                    },
                )
                assert receipt.status_code == 200, receipt.text
                inbox = client.get("/api/messages")
                assert inbox.status_code == 200, inbox.text
                assert (
                    next(item for item in inbox.json()["items"] if item["id"] == request_id)[
                        "unread_count"
                    ]
                    == 0
                )

                assert (
                    client.get(f"/api{path}/{request_id}/messages").json()["status"]
                    == "IN_PROGRESS"
                )
            enroll(client)
        with runtime.begin() as connection:
            with pytest.raises(DBAPIError, match="permission denied"):
                connection.execute(text("DELETE FROM users"))
        with runtime.begin() as connection:
            with pytest.raises(DBAPIError, match="permission denied"):
                connection.execute(text("DELETE FROM auth_audit"))
    finally:
        runtime.dispose()
        with db_engine.begin() as connection:
            connection.execute(text(f'DROP OWNED BY "{role}"'))
            connection.execute(text(f'DROP ROLE "{role}"'))


def test_admin_preview_uses_target_permissions_and_preserves_admin_session(
    client, db_engine, settings
):
    admin_id, email = create_user(db_engine, [Role.ADMIN])
    manager_id, _ = create_user(db_engine, [Role.PROJECT_MANAGER])
    with Session(db_engine) as db:
        admin = db.get(User, admin_id)
        projects = [
            Project(
                code=f"PREVIEW-{i}",
                name=f"Preview project {i}",
                start_date=date(2026, 1, 1),
                main_admin_id=admin_id,
                created_by=admin_id,
                approvers=[admin],
            )
            for i in range(2)
        ]
        db.add_all(projects)
        db.flush()
        db.add(ProjectMembership(user_id=manager_id, project_id=projects[0].id))
        allowed, forbidden = projects[0].id, projects[1].id
        db.commit()
    sign_in(client, email)
    original_cookie = client.cookies.get(settings.cookie_name)
    assert send(client, "/auth/preview", {"user_id": str(manager_id)}).status_code == 200
    me = client.get("/api/auth/me").json()
    assert me["id"] == str(manager_id) and me["can_preview"]
    assert me["roles"] == ["PROJECT_MANAGER"]
    assert me["preview"]["user_id"] == str(manager_id)
    assert [row["id"] for row in client.get("/api/projects").json()] == [str(allowed)]
    assert client.get(f"/api/projects/{forbidden}").status_code == 404
    assert client.get("/api/admin/users").status_code == 403
    assert client.get("/api/auth/sessions").json() == []
    assert client.get("/api/auth/preview/users").status_code == 200
    assert send(client, "/auth/preview", method="DELETE").status_code == 200
    assert client.get("/api/auth/me").json()["id"] == str(admin_id)
    assert client.get("/api/auth/me").json()["preview"] is None
    assert len(client.get("/api/projects").json()) == 2
    assert original_cookie == client.cookies.get(settings.cookie_name)
    with Session(db_engine) as db:
        assert len(list(db.scalars(select(AuthSession)))) == 1
        records = list(db.scalars(select(AuthAudit).where(AuthAudit.event.like("user_preview_%"))))
        assert {record.event for record in records} == {
            "user_preview_started",
            "user_preview_ended",
        }
        assert all(
            record.actor_id == admin_id and record.target_id == manager_id for record in records
        )


@pytest.mark.parametrize(
    "path,body,method",
    [
        (
            "/auth/password",
            {"password": PASSWORD, "new_password": "new long password example"},
            "POST",
        ),
        ("/auth/preferences", {"locale": "en"}, "PATCH"),
        ("/auth/totp/setup", None, "POST"),
        ("/auth/login", {"email": "any@example.org", "password": PASSWORD}, "POST"),
        ("/auth/activate", {"token": "anything", "password": PASSWORD}, "POST"),
        ("/admin/users", {"email": "any@example.org", "display_name": "Any"}, "POST"),
    ],
)
def test_preview_is_read_only_even_when_target_is_an_admin(client, db_engine, path, body, method):
    _, email = create_user(db_engine, [Role.ADMIN])
    target_id, _ = create_user(db_engine, [Role.ADMIN])
    sign_in(client, email)
    assert send(client, "/auth/preview", {"user_id": str(target_id)}).status_code == 200
    result = send(client, path, body, method=method)
    assert result.status_code == 403 and result.json()["detail"] == "preview_read_only"


def test_non_admin_cannot_preview_users(client, db_engine):
    _, email = create_user(db_engine, [Role.ACCOUNTANT])
    target_id, _ = create_user(db_engine)
    sign_in(client, email)
    assert client.get("/api/auth/preview/users").status_code == 403
    assert send(client, "/auth/preview", {"user_id": str(target_id)}).status_code == 403
    assert send(client, "/auth/preview", method="DELETE").status_code == 403


def test_preview_switch_and_exit_do_not_require_password_reentry(client, db_engine):
    _, email = create_user(db_engine, [Role.ADMIN])
    target_id, _ = create_user(db_engine)
    sign_in(client, email)
    assert send(client, "/auth/preview", {"user_id": str(target_id)}).status_code == 200
    with Session(db_engine) as db:
        db.execute(update(AuthSession).values(reauthenticated_at=now() - timedelta(minutes=6)))
        db.commit()
    assert send(client, "/auth/preview", {"user_id": str(target_id)}).status_code == 200
    assert send(client, "/auth/preview", method="DELETE").status_code == 200


def test_preview_returns_to_admin_if_target_is_disabled(client, db_engine):
    admin_id, email = create_user(db_engine, [Role.ADMIN])
    target_id, _ = create_user(db_engine)
    sign_in(client, email)
    assert send(client, "/auth/preview", {"user_id": str(target_id)}).status_code == 200
    with Session(db_engine) as db:
        db.get(User, target_id).is_active = False
        db.commit()
    me = client.get("/api/auth/me").json()
    assert me["id"] == str(admin_id) and me["preview"] is None
    assert send(client, "/auth/preview", {"user_id": str(target_id)}).status_code == 409
