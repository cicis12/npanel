"""Disposable browser-test API. Requires TEST_DATABASE_URL; never seeds its base schema."""

import os
import uuid
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.accounting.models import Project, User
from app.auth.models import ProjectMembership, Role, UserRole
from app.auth.security import PASSWORDS, Settings
from app.main import create_app
from app.storage import FileObjectStore


def main():
    url = os.environ["TEST_DATABASE_URL"]
    schema = "browser_" + uuid.uuid4().hex
    admin = create_engine(url)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    assets = TemporaryDirectory(prefix="npanel-browser-icons-")
    try:
        config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        hashed = PASSWORDS.hash("browser test passphrase 2026")
        with Session(engine) as db:
            first = User(
                email="admin@example.org",
                display_name="Anna · Administrator",
                is_active=True,
                password_hash=hashed,
            )
            manager = User(
                email="manager@example.org",
                display_name="Jan · Kierownik projektu",
                is_active=True,
                password_hash=hashed,
            )
            unassigned = User(
                email="unassigned@example.org",
                display_name="Maria · Nowa kierowniczka",
                is_active=True,
                password_hash=hashed,
            )
            accountant = User(
                email="accountant@example.org",
                display_name="Ola · Księgowa",
                is_active=True,
                password_hash=hashed,
            )
            db.add_all([first, manager, unassigned, accountant])
            db.flush()
            db.add_all(
                [
                    UserRole(user_id=first.id, role=Role.ADMIN),
                    UserRole(user_id=manager.id, role=Role.PROJECT_MANAGER),
                    UserRole(user_id=accountant.id, role=Role.ACCOUNTANT),
                ]
            )
            projects = [
                Project(
                    code=f"MUN-{i}",
                    name=f"Educational MUN {i}",
                    start_date=date(2026, 1, 1),
                    main_admin_id=first.id,
                    created_by=first.id,
                    approvers=[first],
                )
                for i in range(1, 3)
            ]
            db.add_all(projects)
            db.flush()
            db.add(ProjectMembership(user_id=manager.id, project_id=projects[0].id))
            from app.accounting.models import AccountType, BudgetAccount, FiscalAccount, Side
            from tests.test_budget import entry, invoice, line, payment, seed_income

            accounts = [
                db.scalar(select(FiscalAccount).where(FiscalAccount.code == code))
                or FiscalAccount(code=code, name=name, type=kind)
                for code, name, kind in (
                    ("130-01", "Bank PKO", AccountType.ASSET),
                    ("700", "Bilety", AccountType.REVENUE),
                    ("401", "Koszty wydarzenia", AccountType.EXPENSE),
                    ("202", "Dostawcy", AccountType.LIABILITY),
                )
            ]
            for account in accounts:
                account.is_configured = True
            db.add_all(accounts)
            db.flush()
            cash, revenue, expense, payable = (account.id for account in accounts)
            db.add_all(
                [
                    BudgetAccount(account_id=cash, kind="CASH"),
                    BudgetAccount(account_id=payable, kind="PAYABLE"),
                ]
            )
            books = dict(
                admin=first.id, cash=cash, revenue=revenue, expense=expense, payable=payable
            )
            seed_income(db, books, "1000", description="Darowizna ogólna")
            seed_income(db, books, "3000", projects[0].id, description="Bilety Łódź")
            seed_income(db, books, "5000", projects[1].id, description="Secret project funding")
            entry(
                db,
                first.id,
                [line(cash, Side.DEBIT, "250", projects[0].id), line(cash, Side.CREDIT, "250")],
                description="Przydział środków",
            )
            doc = invoice(db, books, "300", projects[0].id)
            payment(db, books, doc, "100", projects[0].id)
            db.commit()
        settings = Settings(
            "http://localhost:" + os.environ.get("E2E_WEB_PORT", "3000"),
            Fernet.generate_key().decode(),
            "browser-test-only-" + uuid.uuid4().hex,
            secure_cookies=False,
        )
        uvicorn.run(
            create_app(settings, engine, icon_store=FileObjectStore(Path(assets.name))),
            host="127.0.0.1",
            port=int(os.environ.get("E2E_API_PORT", "8000")),
            proxy_headers=False,
            access_log=False,
        )
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()
        assets.cleanup()


if __name__ == "__main__":
    main()
