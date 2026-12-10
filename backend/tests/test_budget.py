import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.accounting.budget import matches
from app.accounting.models import (
    AccountType,
    BudgetAccount,
    FiscalAccount,
    InvoiceLedgerLink,
    JournalEntry,
    JournalLine,
    PayableInvoice,
    Project,
    RateSource,
    Side,
)
from app.accounting.posting import post_entry
from app.auth.models import ProjectMembership, Role
from app.main import create_app
from tests.test_auth import ORIGIN, create_user, send, sign_in
from tests.test_auth import settings as settings

DAY = date(2026, 12, 4)


def entry(db, actor, lines, *, description="Operacja", posted=True, day=DAY):
    row = JournalEntry(
        document_reference=f"DOC/{uuid.uuid4().hex[:8]}",
        document_date=day,
        operation_date=day,
        accounting_date=day,
        description=description,
        created_by=actor,
    )
    db.add(row)
    db.flush()
    for account, side, amount, project, currency, original in lines:
        value = Decimal(amount)
        currency_amount = Decimal(original or amount)
        row.lines.append(
            JournalLine(
                account_id=account,
                side=side,
                project_id=project,
                amount=value,
                currency=currency,
                amount_currency=currency_amount,
                exchange_rate=value / currency_amount,
                rate_source=RateSource.PLN if currency == "PLN" else RateSource.NBP,
                rate_date=day if currency == "PLN" else date(2026, 12, 3),
                rate_reference="PLN" if currency == "PLN" else "236/A/NBP/2026",
            )
        )
    db.flush()
    if posted:
        post_entry(db, row.id, actor)
    return row


def line(account, side, amount, project=None, currency="PLN", original=None):
    return account, side, amount, project, currency, original


@pytest.fixture
def books(db_engine, settings):
    admin, admin_email = create_user(db_engine, [Role.ADMIN])
    manager, manager_email = create_user(db_engine, [Role.PROJECT_MANAGER])
    accountant, accountant_email = create_user(db_engine, [Role.ACCOUNTANT])
    with Session(db_engine) as db:
        from app.accounting.models import User

        user = db.get(User, admin)
        projects = [
            Project(
                code=f"MUN-{i}",
                name=f"Project {i}",
                start_date=DAY,
                main_admin_id=admin,
                created_by=admin,
                approvers=[user],
            )
            for i in range(2)
        ]
        accounts = [
            FiscalAccount(is_configured=True, code=code, name=name, type=kind)
            for code, name, kind in (
                ("130-01", "Bank", AccountType.ASSET),
                ("700", "Bilety", AccountType.REVENUE),
                ("401-01", "Koszty", AccountType.EXPENSE),
                ("202-01", "Dostawcy", AccountType.LIABILITY),
                ("201-01", "Należności od operatora", AccountType.ASSET),
            )
        ]
        db.add_all(projects + accounts)
        db.flush()
        p, other = (item.id for item in projects)
        cash, revenue, expense, payable, receivable = (item.id for item in accounts)
        db.add_all(
            [
                BudgetAccount(account_id=cash, kind="CASH"),
                BudgetAccount(account_id=payable, kind="PAYABLE"),
                ProjectMembership(user_id=manager, project_id=p),
            ]
        )
        db.commit()
    with TestClient(
        create_app(settings, db_engine), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as client:
        sign_in(client, admin_email)
        yield dict(
            client=client,
            admin=admin,
            manager=manager,
            manager_email=manager_email,
            accountant_email=accountant_email,
            p=p,
            other=other,
            cash=cash,
            revenue=revenue,
            expense=expense,
            payable=payable,
            receivable=receivable,
        )


def get(books, scope=None, **query):
    return books["client"].get(
        "/api/budget", params={"scope": str(scope or books["p"]), "as_of": DAY.isoformat(), **query}
    )


def seed_income(db, b, amount="1000", project=None, **kw):
    return entry(
        db,
        b["admin"],
        [
            line(b["cash"], Side.DEBIT, amount, project),
            line(b["revenue"], Side.CREDIT, amount, project),
        ],
        **kw,
    )


def invoice(db, b, amount="300", project=None, currency="PLN", original=None):
    doc = PayableInvoice(
        number="FV/2026/12",
        supplier_name="Dostawca MUN",
        currency=currency,
        due_date=date(2026, 12, 15),
        created_by=b["admin"],
    )
    db.add(doc)
    db.flush()
    journal = entry(
        db,
        b["admin"],
        [
            line(b["expense"], Side.DEBIT, amount, project, currency, original),
            line(b["payable"], Side.CREDIT, amount, project, currency, original),
        ],
    )
    payable_line = next(row for row in journal.lines if row.account_id == b["payable"])
    db.add(InvoiceLedgerLink(created_by=b["admin"], invoice_id=doc.id, line_id=payable_line.id))
    db.flush()
    return doc


def payment(db, b, doc, amount="100", project=None, currency="PLN", original=None):
    journal = entry(
        db,
        b["admin"],
        [
            line(b["payable"], Side.DEBIT, amount, project, currency, original),
            line(b["cash"], Side.CREDIT, amount, project, currency, original),
        ],
    )
    db.add(
        InvoiceLedgerLink(
            created_by=b["admin"],
            invoice_id=doc.id,
            line_id=next(row.id for row in journal.lines if row.account_id == b["payable"]),
        )
    )
    db.flush()


def test_cash_unpaid_partial_payment_and_projection(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, project=b["p"])
        doc = invoice(db, b, project=b["p"])
        payment(db, b, doc, project=b["p"])
        db.commit()
    result = get(b).json()
    assert result["balance"] == "900.00" and result["unpaid_total"] == "200.00"
    assert result["projected_balance"] == "700.00" and result["projection_complete"]
    assert len(result["unpaid_invoices"]) == 1
    assert result["unpaid_invoices"][0]["amount_currency"] == "200.000000"
    assert [row["balance_after"] for row in result["history"]] == ["900.00", "1000.00"]


def test_allocation_general_to_project_and_consolidated_reconciliation(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b)
        entry(
            db,
            b["admin"],
            [line(b["cash"], Side.DEBIT, "250", b["p"]), line(b["cash"], Side.CREDIT, "250")],
            description="Przesunięcie analityczne",
        )
        db.commit()
    assert get(b, "general").json()["balance"] == "750.00"
    assert get(b).json()["balance"] == "250.00"
    assert get(b, "projects").json()["balance"] == "250.00"
    total = get(b, "foundation").json()
    assert (
        total["balance"] == "1000.00"
        and total["increases"] == "1000.00"
        and total["decreases"] == "0.00"
    )
    assert total["history"][0]["change"] == "0.00"


def test_unpaid_invoices_are_not_cash_and_processor_receivables_are_not_cash(books, db_engine):
    b = books
    with Session(db_engine) as db:
        invoice(db, b, project=b["p"])
        entry(
            db,
            b["admin"],
            [
                line(b["receivable"], Side.DEBIT, "500", b["p"]),
                line(b["revenue"], Side.CREDIT, "500", b["p"]),
            ],
        )
        db.commit()
    result = get(b).json()
    assert result["balance"] == "0.00" and result["projected_balance"] == "-300.00"
    assert not result["history"]


def test_manager_can_only_read_own_project_and_fuzzy_search_does_not_leak(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, project=b["p"], description="Bilety Łódź")
        seed_income(db, b, project=b["other"], description="SECRET-GRANT")
        db.commit()
    sign_in(b["client"], b["manager_email"])
    for scope in ("general", "foundation", "projects"):
        assert get(b, scope).status_code == 403
    assert get(b, b["other"]).status_code == 404
    assert b["client"].get("/api/budget/accounts").status_code == 403
    visible = get(b, q="bielty lodz").json()
    assert visible["history_count"] == 1 and visible["balance"] == "1000.00"
    assert get(b, q="secret").json()["history"] == []
    assert "SECRET" not in str(visible)


def test_search_pagination_does_not_change_balance_or_running_balances(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, "100", b["p"], description="Alpha")
        seed_income(db, b, "200", b["p"], description="Bravo")
        seed_income(db, b, "300", b["p"], description="Charlie")
        db.commit()
    first = get(b, limit=1).json()
    second = get(b, limit=1, offset=1).json()
    search = get(b, q="alpha").json()
    assert first["balance"] == second["balance"] == search["balance"] == "600.00"
    assert first["history"][0]["balance_after"] == "600.00"
    assert second["history"][0]["balance_after"] == "300.00"
    assert search["history"][0]["balance_after"] == "100.00"


def test_drafts_and_future_entries_excluded(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, project=b["p"], posted=False)
        seed_income(db, b, project=b["p"], day=date(2027, 1, 1))
        db.commit()
    assert get(b).json()["balance"] == "0.00"


def test_foreign_currency_partial_and_full_settlement(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, project=b["p"])
        doc = invoice(db, b, "430", b["p"], "EUR", "100")
        payment(db, b, doc, "172", b["p"], "EUR", "40")
        doc_id = doc.id
        db.commit()
    result = get(b).json()
    assert result["balance"] == "828.00" and result["unpaid_total"] == "258.00"
    assert result["unpaid_invoices"][0]["amount_currency"] == "60.000000"
    assert result["projected_balance"] == "570.00"
    with Session(db_engine) as db:
        payment(db, b, db.get(PayableInvoice, doc_id), "258", b["p"], "EUR", "60")
        db.commit()
    result = get(b).json()
    assert not result["unpaid_invoices"] and result["projected_balance"] == "570.00"


def test_unmatched_payable_lines_suppress_projection(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, project=b["p"])
        entry(
            db,
            b["admin"],
            [
                line(b["expense"], Side.DEBIT, "100", b["p"]),
                line(b["payable"], Side.CREDIT, "100", b["p"]),
            ],
        )
        db.commit()
    result = get(b).json()
    assert result["unmatched_payable_lines"] == 1
    assert result["projected_balance"] is None and not result["projection_complete"]


def test_no_mapping_does_not_invent_zero_balance(books, db_engine):
    from sqlalchemy import delete

    with Session(db_engine) as db:
        db.execute(delete(BudgetAccount))
        db.commit()
    result = get(books).json()
    assert result["balance"] is None and result["unpaid_total"] is None
    assert result["projected_balance"] is None


def test_account_classification_authorization_validation_and_preview(books):
    b = books
    client = b["client"]
    data = {"cash_account_ids": [str(b["cash"])], "payable_account_ids": [str(b["payable"])]}
    assert send(client, "/budget/accounts", data, method="PUT").status_code == 200
    bad = {**data, "cash_account_ids": [str(b["revenue"])]}
    assert send(client, "/budget/accounts", bad, method="PUT").status_code == 422
    assert client.put("/api/budget/accounts", json=data).status_code == 403
    assert send(client, "/auth/preview", {"user_id": str(b["manager"])}).status_code == 200
    assert (
        send(client, "/budget/accounts", data, method="PUT").json()["detail"] == "preview_read_only"
    )
    assert get(b, "foundation").status_code == 403
    assert send(client, "/auth/preview", method="DELETE").status_code == 200
    sign_in(client, b["accountant_email"])
    assert get(b, "foundation").status_code == 200
    assert send(client, "/budget/accounts", data, method="PUT").status_code == 200


def test_split_invoice_scopes_only_include_the_projects_own_share(books, db_engine):
    b = books
    with Session(db_engine) as db:
        doc = invoice(db, b, "100", b["p"])
        row = entry(
            db,
            b["admin"],
            [
                line(b["expense"], Side.DEBIT, "900", b["other"]),
                line(b["payable"], Side.CREDIT, "900", b["other"]),
            ],
        )
        db.add(
            InvoiceLedgerLink(
                created_by=b["admin"],
                invoice_id=doc.id,
                line_id=next(item.id for item in row.lines if item.account_id == b["payable"]),
            )
        )
        db.commit()
    sign_in(b["client"], b["manager_email"])
    result = get(b).json()
    assert result["unpaid_total"] == "100.00"
    assert result["unpaid_invoices"][0]["outstanding"] == "100.00"


def test_decimal_amounts_above_javascript_safe_integer(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, "9007199254740993.01", b["p"])
        db.commit()
    assert get(b).json()["balance"] == "9007199254740993.01"


def test_invoice_link_currency_guard(books, db_engine):
    b = books
    with Session(db_engine) as db:
        doc = invoice(db, b, "430", b["p"], "EUR", "100")
        row = entry(
            db,
            b["admin"],
            [
                line(b["payable"], Side.DEBIT, "10", b["p"]),
                line(b["cash"], Side.CREDIT, "10", b["p"]),
            ],
        )
        db.add(InvoiceLedgerLink(created_by=b["admin"], invoice_id=doc.id, line_id=row.lines[0].id))
        with pytest.raises(DBAPIError, match="currencies must match"):
            db.flush()
        db.rollback()


def test_fuzzy_search_handles_polish_accents_and_typos():
    assert matches("bielty lodz", "Bilety na konferencję w Łodzi")
    assert not matches("grant", "Bilety na konferencję")


def test_activity_combines_cash_and_unpaid_invoices_in_chronological_order(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, project=b["p"], description="Bilety MUN")
        doc = invoice(db, b, project=b["p"])
        payment(db, b, doc, project=b["p"])
        db.commit()
    result = get(b).json()
    activity = result["activity"]
    assert [row["status"] for row in activity] == ["PAID", "UNPAID", "PAID"]
    assert [row["change"] for row in activity] == ["1000.00", "-200.00", "-100.00"]
    assert [row["posted_at"] for row in activity] == sorted(row["posted_at"] for row in activity)
    assert activity[1]["document_number"] == activity[2]["document_number"] == "FV/2026/12"
    assert activity[2]["name"] == "Dostawca MUN"
    assert "source_credit" not in result["unpaid_invoices"][0]
    assert result["balance"] == "900.00" and result["projected_balance"] == "700.00"


def test_unpaid_filter_is_applied_before_pagination_and_does_not_change_totals(books, db_engine):
    b = books
    with Session(db_engine) as db:
        for _ in range(3):
            seed_income(db, b, "100", b["p"])
        invoice(db, b, "50", b["p"])
        db.commit()
    result = get(b, unpaid_only="true", limit=1).json()
    assert result["activity_count"] == 1
    assert len(result["activity"]) == 1 and result["activity"][0]["status"] == "UNPAID"
    assert result["activity"][0]["change"] == "-50.00"
    assert result["balance"] == "300.00" and result["projected_balance"] == "250.00"
    assert get(b, unpaid_only="true", q="fv/2026").json()["activity_count"] == 1
    assert get(b, unpaid_only="true", offset=1).json()["activity"] == []


def test_paid_invoice_is_not_listed_as_an_additional_cash_deduction(books, db_engine):
    b = books
    with Session(db_engine) as db:
        seed_income(db, b, project=b["p"])
        doc = invoice(db, b, "300", b["p"])
        payment(db, b, doc, "300", b["p"])
        db.commit()
    result = get(b).json()
    assert result["balance"] == result["projected_balance"] == "700.00"
    assert result["activity_count"] == 2
    assert all(row["status"] == "PAID" for row in result["activity"])
    assert get(b, unpaid_only="true").json()["activity_count"] == 0
