from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.auth.models import Role
from app.main import create_app
from tests.test_auth import ORIGIN, create_user, sign_in
from tests.test_auth import settings as settings


def test_health_checks_the_schema_used_by_project_loading(db_engine, settings):
    _, email = create_user(db_engine, [Role.ADMIN])
    with TestClient(
        create_app(settings, db_engine), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as client:
        assert client.get("/api/health").status_code == 200
        sign_in(client, email)
        # Reproduce the live failure: the frontend is updated but its icon column is missing.
        with db_engine.begin() as connection:
            connection.execute(text("ALTER TABLE projects DROP COLUMN icon_name"))
        for path in ("/api/health", "/api/projects"):
            response = client.get(path)
            assert response.status_code == 503
            assert response.json() == {"detail": "database_not_ready"}
            assert "SELECT" not in response.text and "icon_name" not in response.text


def test_health_reports_an_unavailable_database_without_connection_details(settings):
    class UnavailableEngine:
        def connect(self):
            raise OperationalError("private connection details", {}, OSError("private host"))

    with TestClient(create_app(settings, UnavailableEngine()), base_url=ORIGIN) as client:
        result = client.get("/api/health")
        assert result.status_code == 503
        assert result.json() == {"detail": "database_unavailable"}
        assert "private" not in result.text
