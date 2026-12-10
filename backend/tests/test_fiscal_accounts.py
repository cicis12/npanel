import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.accounting.models import FiscalAccount, JournalEntry, JournalLine, Side
from app.accounting.posting import post_entry
from tests.test_auth import send, sign_in
from tests.test_auth import settings as settings
from tests.test_budget import books as books
from tests.test_budget import entry, line, seed_income
from tests.test_projects import project_client as project_client


def details(account, **changes):
    return {
        "code": account["code"],
        "name": account["name"],
        "type": account["type"],
        "description": "Zasady przyjęte w planie kont fundacji.",
        "classification": None,
        "is_configured": True,
        **changes,
    }


def test_defaults_are_incomplete_and_cannot_be_used_until_configured(project_client, db_engine):
    client, _, admin = project_client
    accounts = client.get("/api/accountant/accounts").json()
    assert [a["code"] for a in accounts] == [
        "130",
        "201",
        "202",
        "225",
        "401",
        "402",
        "409",
        "701",
        "705",
        "840",
    ]
    assert all(not a["is_configured"] for a in accounts)
    assert client.get("/api/accountant/options").json()["accounts"] == []
    account = accounts[0]
    path = f"/accountant/accounts/{account['id']}"
    assert (
        send(
            client, path, details(account, description="", is_configured=False), method="PUT"
        ).status_code
        == 200
    )
    with Session(db_engine) as db:
        draft = JournalEntry(
            document_reference="TEST",
            document_date=date(2026, 12, 1),
            operation_date=date(2026, 12, 1),
            accounting_date=date(2026, 12, 1),
            description="Draft",
            created_by=admin,
        )
        db.add(draft)
        db.flush()
        with pytest.raises(DBAPIError, match="Account details not set"):
            db.add(
                JournalLine(
                    journal_entry_id=draft.id,
                    account_id=uuid.UUID(account["id"]),
                    side="DEBIT",
                    currency="PLN",
                    amount_currency=Decimal(1),
                    exchange_rate=Decimal(1),
                    rate_source="PLN",
                    rate_date=date(2026, 12, 1),
                    rate_reference="PLN",
                    amount=Decimal(1),
                )
            )
            db.flush()
        db.rollback()
    saved = send(
        client, path, details(account, classification="CASH", description=""), method="PUT"
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["is_configured"] and saved.json()["description"] == ""
    assert [a["id"] for a in client.get("/api/accountant/options").json()["accounts"]] == [
        account["id"]
    ]
    # New accounts cannot bypass the seeded-account readiness rule.
    created = send(
        client, "/accountant/accounts", dict(code="130-02", name="Drugi bank", type="ASSET")
    )
    assert created.status_code == 201
    assert not next(
        a for a in client.get("/api/accountant/accounts").json() if a["id"] == created.json()["id"]
    )["is_configured"]


def test_trial_balance_separates_opening_period_ytd_and_drafts(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, "100", day=date(2025, 12, 31))
        seed_income(db, b, "20", day=date(2026, 1, 5))
        seed_income(db, b, "30", day=date(2026, 12, 4))
        seed_income(db, b, "999", posted=False)
        seed_income(db, b, "777", day=date(2027, 1, 1))
        db.commit()
    response = b["client"].get(
        "/api/accountant/trial-balance",
        params=dict(start="2026-12-01", end="2026-12-31", year_start="2026-01-01"),
    )
    assert response.status_code == 200, response.text
    result = response.json()
    cash = next(r for r in result["rows"] if r["id"] == str(b["cash"]))
    assert Decimal(cash["opening"]["debit"]) == 100
    assert Decimal(cash["period_opening"]["debit"]) == 120
    assert Decimal(cash["period"]["debit"]) == 30
    assert Decimal(cash["ytd"]["debit"]) == 50
    assert Decimal(cash["closing"]["debit"]) == 150
    assert result["balanced"] and Decimal(result["totals"]["period"]["debit"]) == 30
    assert (
        b["client"]
        .get(
            "/api/accountant/trial-balance",
            params=dict(start="2026-01-01", end="2026-12-31", year_start="2026-02-01"),
        )
        .status_code
        == 422
    )


def test_opening_journal_is_not_period_turnover(books, db_engine):
    b = books
    with Session(db_engine) as db:
        opening = seed_income(db, b, "100", day=date(2026, 1, 1), posted=False)
        opening.entry_type = "BO"
        post_entry(db, opening.id, b["admin"])
        seed_income(db, b, "10", day=date(2026, 1, 1))
        db.commit()
    report = (
        b["client"]
        .get(
            "/api/accountant/trial-balance",
            params=dict(start="2026-01-01", end="2026-01-31", year_start="2026-01-01"),
        )
        .json()
    )
    cash = next(r for r in report["rows"] if r["id"] == str(b["cash"]))
    assert Decimal(cash["opening"]["debit"]) == 100
    assert Decimal(cash["period_opening"]["debit"]) == 100
    assert Decimal(cash["period"]["debit"]) == 10
    assert Decimal(cash["closing"]["debit"]) == 110


def test_ledger_running_balance_is_stable_across_pages_and_shows_full_journal(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, "100", day=date(2026, 1, 1))
        seed_income(db, b, "20", day=date(2026, 12, 1))
        entry(
            db,
            b["admin"],
            [line(b["expense"], Side.DEBIT, "5"), line(b["cash"], Side.CREDIT, "5")],
            day=date(2026, 12, 2),
        )
        seed_income(db, b, "999", posted=False)
        db.commit()
    path = f"/api/accountant/accounts/{b['cash']}/ledger"
    params = dict(start="2026-12-01", end="2026-12-31", limit=1)
    first = b["client"].get(path, params=params)
    assert first.status_code == 200, first.text
    assert Decimal(first.json()["opening"]["debit"]) == 100
    assert Decimal(first.json()["rows"][0]["balance"]["debit"]) == 120
    assert first.json()["has_more"]
    second = b["client"].get(path, params={**params, "offset": 1}).json()
    assert Decimal(second["rows"][0]["balance"]["debit"]) == 115
    assert len(second["rows"][0]["lines"]) == 2 and not second["has_more"]
    sign_in(b["client"], b["manager_email"])
    assert b["client"].get(path, params=params).status_code == 403
    assert b["client"].get("/api/accountant/accounts").status_code == 403


def test_used_accounts_cannot_be_redefined_or_deconfigured(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, "100")
        db.commit()
    accounts = b["client"].get("/api/accountant/accounts").json()
    bank = next(a for a in accounts if a["id"] == str(b["cash"]))
    path = f"/accountant/accounts/{bank['id']}"
    assert (
        send(
            b["client"], path, details(bank, name="Changed", classification="CASH"), method="PUT"
        ).status_code
        == 409
    )
    assert (
        send(
            b["client"],
            path,
            details(bank, classification="CASH", is_configured=False),
            method="PUT",
        ).status_code
        == 409
    )
    assert (
        send(b["client"], path, details(bank, classification="CASH"), method="PUT").status_code
        == 200
    )
    with Session(db_engine) as db:
        with pytest.raises(DBAPIError, match="cannot be deconfigured"):
            db.execute(
                update(FiscalAccount)
                .where(FiscalAccount.id == b["cash"])
                .values(is_configured=False)
            )
            db.commit()
        db.rollback()


def test_upgrade_preserves_existing_chart_on_default_code_conflict(db_engine):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    config = Config("alembic.ini")
    with db_engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0013")
        original = uuid.uuid4()
        connection.execute(
            text(
                "INSERT INTO fiscal_accounts(id,code,name,type) "
                "VALUES(:id,'202','Existing adopted account','LIABILITY')"
            ),
            dict(id=original),
        )
        command.upgrade(config, "head")
        rows = list(
            connection.execute(
                text("SELECT id,code,name,is_configured FROM fiscal_accounts ORDER BY code")
            )
        )
        assert len(rows) == 10
        retained = next(row for row in rows if row.code == "202")
        assert (
            retained.id == original
            and retained.name == "Existing adopted account"
            and retained.is_configured
        )
        assert all(not row.is_configured for row in rows if row.code != "202")
