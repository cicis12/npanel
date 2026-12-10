import json
import uuid
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounting.models import Project, User
from app.auth.models import ProjectMembership, Role, UserRole
from app.auth.security import AuthError
from app.main import create_app
from app.project_icons import MAX_ICON_BYTES, validate_icon
from tests.test_auth import ORIGIN, create_user, send, sign_in
from tests.test_auth import settings as settings


class MemoryStore:
    def __init__(self):
        self.data = {}
        self.deleted = []

    def put(self, key, data, content_type):
        self.data[key] = data

    def get(self, key):
        return self.data[key]

    def delete(self, key):
        self.deleted.append(key)
        self.data.pop(key, None)


@pytest.fixture
def project_client(db_engine, settings):
    store = MemoryStore()
    admin_id, email = create_user(db_engine, [Role.ADMIN])
    with TestClient(
        create_app(settings, db_engine, icon_store=store),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN},
    ) as client:
        sign_in(client, email)
        yield client, store, admin_id


def body(admin_id, **overrides):
    return {
        "code": "MUN-2026",
        "name": "Foundation event",
        "start_date": "2026-12-01",
        "main_admin_id": str(admin_id),
        "approver_ids": [str(admin_id)],
        **overrides,
    }


def create(client, payload, icon=None):
    return client.post(
        "/api/admin/projects",
        data={"data": json.dumps(payload)},
        files={"icon": icon} if icon else None,
        headers={"X-CSRF-Token": client.cookies.get("npanel_csrf", "")},
    )


def png(size=(32, 16)):
    data = BytesIO()
    Image.new("RGBA", size, (255, 193, 7, 255)).save(data, "PNG")
    return data.getvalue()


def test_create_project_with_material_icon_and_memberships(project_client, db_engine):
    client, store, admin = project_client
    manager, email = create_user(db_engine, [Role.PROJECT_MANAGER])
    result = create(client, body(admin, icon_name="school", manager_ids=[str(manager)]))
    assert result.status_code == 201, result.text
    project = result.json()
    assert project["icon_name"] == "school" and project["icon_url"] is None
    assert project["approval_policy"] == "ALL" and project["end_date"] is None
    assert not store.data
    sign_in(client, email)
    assert [row["id"] for row in client.get("/api/projects").json()] == [project["id"]]


def test_uploaded_svg_is_stored_privately_and_served_as_image(project_client, db_engine):
    client, store, admin = project_client
    source = (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        b'<path fill="#FFC107" d="M0 0h12v12H0z"/></svg>'
    )
    result = create(
        client, body(admin, icon_name=None), ("../../untrusted.svg", source, "image/svg+xml")
    )
    assert result.status_code == 201, result.text
    project = result.json()
    assert project["icon_name"] is None and project["icon_url"]
    assert len(store.data) == 1 and "untrusted" not in next(iter(store.data))
    response = client.get(project["icon_url"])
    assert response.status_code == 200 and response.headers["content-type"] == "image/svg+xml"
    assert response.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert b'width="64"' in response.content
    _, manager_email = create_user(db_engine, [Role.PROJECT_MANAGER])
    sign_in(client, manager_email)
    assert client.get(project["icon_url"]).status_code == 404


def test_raster_is_resized_reencoded_and_does_not_trust_mime(project_client):
    client, store, admin = project_client
    result = create(
        client, body(admin, icon_name=None), ("not-really.svg", png((800, 400)), "image/svg+xml")
    )
    assert result.status_code == 201, result.text
    response = client.get(result.json()["icon_url"])
    assert response.headers["content-type"] == "image/png"
    with Image.open(BytesIO(response.content)) as image:
        assert image.size == (256, 128)


@pytest.mark.parametrize(
    "source",
    [
        b'<svg viewBox="0 0 24 24" onload="alert(1)"><path d="M0 0"/></svg>',
        b'<svg viewBox="0 0 24 24"><script>alert(1)</script></svg>',
        b'<svg viewBox="0 0 24 24"><foreignObject><p>HTML</p></foreignObject></svg>',
        b'<svg viewBox="0 0 24 24"><image href="https://evil.example/track"/></svg>',
        b'<svg viewBox="0 0 24 24"><path fill="url(https://evil.example)" d="M0 0"/></svg>',
        b'<svg viewBox="0 0 24 24"><path style="fill:red" d="M0 0"/></svg>',
        (
            b'<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
            b'<svg viewBox="0 0 24 24">&x;</svg>'
        ),
        rb'<svg viewBox="0 0 24 24"><path fill="u\72l(//evil.example)" d="M0 0"/></svg>',
        b'<svg viewBox="0 0 24 24"><animate attributeName="href"/></svg>',
        b'<svg><path d="M0 0"/></svg>',
        b"<html><script>alert(1)</script></html>",
        b"not an image",
    ],
)
def test_active_or_invalid_images_are_rejected_without_project_or_object(
    project_client, db_engine, source
):
    client, store, admin = project_client
    result = create(client, body(admin, icon_name=None), ("icon.svg", source, "image/svg+xml"))
    assert result.status_code == 400, result.text
    assert result.json()["detail"] == "invalid_icon" and not store.data
    with Session(db_engine) as db:
        assert db.scalar(select(Project.id)) is None


def test_large_icon_rejected(project_client):
    client, store, admin = project_client
    result = create(
        client, body(admin, icon_name=None), ("x.png", b"x" * (MAX_ICON_BYTES + 1), "image/png")
    )
    assert result.status_code == 413 and not store.data


@pytest.mark.parametrize(
    "overrides", [{"approver_ids": []}, {"end_date": "2026-01-01"}, {"icon_name": "not_an_icon"}]
)
def test_invalid_project_configuration_rejected(project_client, overrides):
    client, _, admin = project_client
    assert create(client, body(admin, **overrides)).status_code in {400, 422}


def test_duplicate_project_does_not_upload_a_second_icon(project_client):
    client, store, admin = project_client
    assert create(client, body(admin)).status_code == 201
    result = create(client, body(admin, icon_name=None), ("x.png", png(), "image/png"))
    assert result.status_code == 409 and not store.data


def test_only_admins_can_create_and_preview_cannot_write(project_client, db_engine):
    client, _, admin = project_client
    manager, email = create_user(db_engine, [Role.PROJECT_MANAGER])
    assert send(client, "/auth/preview", {"user_id": str(manager)}).status_code == 200
    assert create(client, body(admin)).status_code == 403
    assert send(client, "/auth/preview", method="DELETE").status_code == 200
    sign_in(client, email)
    assert create(client, body(admin)).status_code == 403


def test_storage_failure_rolls_back_project_and_attempts_cleanup(project_client, db_engine):
    client, store, admin = project_client

    def fail(key, data, content_type):
        raise AuthError("storage_unavailable", 503)

    store.put = fail
    response = create(client, body(admin, icon_name=None), ("x.png", png(), "image/png"))
    assert response.status_code == 503 and len(store.deleted) == 1
    with Session(db_engine) as db:
        assert db.scalar(select(Project.id)) is None


def test_excessive_dimensions_rejected_before_decode():
    with pytest.raises(AuthError, match="invalid_icon"):
        validate_icon(png((4097, 1)))


@pytest.mark.parametrize("viewbox", ["0 0 NaN 24", "0 0 -24 24", "0 0 0 0", "invalid"])
def test_invalid_svg_coordinate_system_rejected(viewbox):
    with pytest.raises(AuthError):
        validate_icon(f'<svg viewBox="{viewbox}"><circle cx="1" cy="1" r="1"/></svg>'.encode())


def test_commit_failure_returns_error_and_cleans_up_uploaded_object(
    project_client, db_engine, monkeypatch
):
    client, store, admin = project_client
    commit = Session.commit

    def fail_icon_commit(db):
        if db.info.get("pending_icons"):
            raise RuntimeError("Simulated commit failure")
        return commit(db)

    monkeypatch.setattr(Session, "commit", fail_icon_commit)
    with TestClient(
        client.app, base_url=ORIGIN, headers={"Origin": ORIGIN}, raise_server_exceptions=False
    ) as failing_client:
        failing_client.cookies.update(client.cookies)
        result = create(failing_client, body(admin, icon_name=None), ("x.png", png(), "image/png"))
        assert result.status_code == 500
    assert not store.data and len(store.deleted) == 1
    with Session(db_engine) as db:
        assert db.scalar(select(Project.id)) is None


def edit(client, project_id, payload, icon=None):
    return client.put(
        f"/api/admin/projects/{project_id}",
        data={"data": json.dumps(payload)},
        files={"icon": icon} if icon else None,
        headers={"X-CSRF-Token": client.cookies.get("npanel_csrf", "")},
    )


def test_edit_details_and_replace_managers_without_affecting_other_projects(
    project_client, db_engine
):
    client, _, admin = project_client
    first, first_email = create_user(db_engine)  # No existing manager role required.
    second, second_email = create_user(db_engine, [Role.ACCOUNTANT])
    approver, _ = create_user(db_engine, [Role.ADMIN])
    original = create(client, body(admin, manager_ids=[str(first)])).json()
    other = create(client, body(admin, code="OTHER", manager_ids=[str(first)])).json()
    response = edit(
        client,
        original["id"],
        body(
            second,
            code="RENAMED",
            name="Updated event",
            start_date="2027-01-01",
            end_date="2027-02-01",
            status="ARCHIVED",
            approval_policy="ANY",
            approver_ids=[str(approver)],
            manager_ids=[str(second)],
            icon_name="public",
        ),
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["name"] == "Updated event" and result["code"] == "RENAMED"
    assert result["status"] == "ARCHIVED" and result["approval_policy"] == "ANY"
    assert result["start_date"] == "2027-01-01" and result["end_date"] == "2027-02-01"
    assert result["main_admin_id"] == str(second)
    assert result["manager_ids"] == [str(second)]
    assert result["approver_ids"] == [str(approver)] and result["icon_name"] == "public"
    with Session(db_engine) as db:
        assert db.get(Project, original["id"]).created_by == admin
        assert set(db.scalars(select(UserRole.role).where(UserRole.user_id == second))) == {
            Role.ACCOUNTANT,
            Role.PROJECT_MANAGER,
        }
        assert set(
            db.scalars(
                select(ProjectMembership.project_id).where(ProjectMembership.user_id == first)
            )
        ) == {uuid.UUID(other["id"])}
    sign_in(client, first_email)
    assert [row["id"] for row in client.get("/api/projects").json()] == [other["id"]]
    assert client.get(f"/api/projects/{original['id']}").status_code == 404
    sign_in(client, second_email)
    assert len(client.get("/api/projects").json()) == 2  # Accountant access preserved.


def test_multiple_managers_receive_role_and_immediate_scoped_access(project_client, db_engine):
    client, _, admin = project_client
    first, first_email = create_user(db_engine)
    second, second_email = create_user(db_engine)
    project = create(client, body(first, manager_ids=[str(first), str(second)])).json()
    assert set(project["manager_ids"]) == {str(first), str(second)}
    for email in (first_email, second_email):
        sign_in(client, email)
        assert client.get("/api/auth/me").json()["roles"] == ["PROJECT_MANAGER"]
        assert [row["id"] for row in client.get("/api/projects").json()] == [project["id"]]
        assert create(client, body(admin)).status_code == 403
        assert edit(client, project["id"], body(admin)).status_code == 403


def test_only_admins_edit_projects_and_preview_is_read_only(project_client, db_engine):
    client, _, admin = project_client
    project = create(client, body(admin)).json()
    for role in (Role.ACCOUNTANT, Role.PROJECT_MANAGER):
        _, email = create_user(db_engine, [role])
        sign_in(client, email)
        assert edit(client, project["id"], body(admin)).status_code == 403
    with Session(db_engine) as db:
        admin_email = db.get(User, admin).email
    sign_in(client, admin_email)
    target, _ = create_user(db_engine, [Role.ADMIN])
    assert send(client, "/auth/preview", {"user_id": str(target)}).status_code == 200
    assert edit(client, project["id"], body(admin)).json()["detail"] == "preview_read_only"


def test_edit_requires_csrf(project_client):
    client, _, admin = project_client
    project = create(client, body(admin)).json()
    result = client.put(
        f"/api/admin/projects/{project['id']}", data={"data": json.dumps(body(admin))}
    )
    assert result.status_code == 403 and result.json()["detail"] == "invalid_csrf"


@pytest.mark.parametrize(
    "overrides",
    [
        {"approver_ids": []},
        {"end_date": "2020-01-01"},
        {"status": "INVALID"},
        {"icon_name": "bogus"},
        {"manager_ids": ["00000000-0000-0000-0000-000000000000"]},
    ],
)
def test_invalid_edit_leaves_original_unchanged(project_client, overrides):
    client, _, admin = project_client
    project = create(client, body(admin)).json()
    response = edit(client, project["id"], body(admin, name="Must roll back", **overrides))
    assert response.status_code in {400, 422}
    assert client.get(f"/api/projects/{project['id']}").json() == project


def test_edit_preserves_and_replaces_private_icon(project_client):
    client, store, admin = project_client
    project = create(client, body(admin, icon_name=None), ("x.png", png(), "image/png")).json()
    original_key = next(iter(store.data))
    response = edit(client, project["id"], body(admin, name="Renamed", icon_name=None))
    assert response.status_code == 200 and list(store.data) == [original_key]
    assert response.json()["icon_url"] == project["icon_url"]
    response = edit(
        client, project["id"], body(admin, icon_name=None), ("new.png", png((10, 10)), "image/png")
    )
    assert response.status_code == 200 and len(store.data) == 1
    assert original_key in store.deleted
    response = edit(client, project["id"], body(admin, icon_name="school"))
    assert response.status_code == 200 and not store.data
    assert response.json()["icon_url"] is None


def test_failed_edit_preserves_previous_icon_and_assignments(project_client, db_engine):
    client, store, admin = project_client
    project = create(client, body(admin, icon_name=None), ("x.png", png(), "image/png")).json()
    original_key = next(iter(store.data))
    create(client, body(admin, code="TAKEN"))
    response = edit(client, project["id"], body(admin, code="TAKEN", icon_name="school"))
    assert response.status_code == 409 and original_key in store.data
    assert client.get(f"/api/projects/{project['id']}").json() == project

    def fail(key, data, content_type):
        raise AuthError("storage_unavailable", 503)

    store.put = fail
    response = edit(
        client,
        project["id"],
        body(admin, name="Must roll back", icon_name=None),
        ("new.png", png(), "image/png"),
    )
    assert response.status_code == 503
    assert list(store.data) == [original_key] and original_key not in store.deleted
    assert client.get(f"/api/projects/{project['id']}").json() == project


def test_activity_type_is_saved_and_older_edit_clients_preserve_it(project_client):
    client, _, admin = project_client
    paid = create(client, body(admin)).json()
    assert paid["activity_type"] == "PAID"
    updated = edit(client, paid["id"], body(admin, activity_type="UNPAID"))
    assert updated.status_code == 200, updated.text
    assert updated.json()["activity_type"] == "UNPAID"
    assert (
        edit(client, paid["id"], body(admin, name="New name")).json()["activity_type"] == "UNPAID"
    )
    assert client.get(f"/api/projects/{paid['id']}").json()["activity_type"] == "UNPAID"
    invalid = edit(client, paid["id"], body(admin, activity_type="OTHER"))
    assert invalid.status_code == 422
