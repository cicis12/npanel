import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.accounting.models import BudgetAccount, FiscalAccount, JournalEntry, JournalLine, User
from app.accounting.posting import post_entry
from app.processing import elixir
from app.processing.models import (
    AccountingPeriodLock,
    AccountingQueue,
    BankEvidence,
    RequestResolution,
)
from app.processing.service import make_entry
from app.reimbursements.models import ReimbursementRequest
from tests.test_auth import send, sign_in
from tests.test_auth import settings as settings
from tests.test_projects import project_client as project_client
from tests.test_reimbursements import ACCOUNT, payload, submit
from tests.test_reimbursements import workspace as workspace


@pytest.fixture
def accounting_case(workspace, db_engine):
    client, store, admin, manager, email, project = workspace
    with Session(db_engine) as db:
        admin_email = db.get(User, admin).email
        expense = FiscalAccount(is_configured=True, code="402-01", name="Catering", type="EXPENSE")
        liability = FiscalAccount(
            is_configured=True, code="234-01", name="Rozrachunki", type="LIABILITY"
        )
        bank = FiscalAccount(is_configured=True, code="130-01", name="Bank", type="ASSET")
        db.add_all([expense, liability, bank])
        db.flush()
        db.add_all(
            [
                BudgetAccount(account_id=bank.id, kind="CASH"),
                BudgetAccount(account_id=liability.id, kind="PAYABLE"),
            ]
        )
        plan = dict(
            expense_account_id=str(expense.id),
            liability_account_id=str(liability.id),
            bank_account_id=str(bank.id),
            operation_date="2026-12-04",
            accounting_date="2026-12-04",
            due_date="2026-12-10",
            payment=payload()["payout"],
            source_account=ACCOUNT,
            payment_title="Zwrot za catering",
            recipient_address="Warszawa 00-001",
            evidence_checked=True,
            ordinary_expense=True,
        )
        db.commit()
    return dict(
        client=client,
        store=store,
        admin=admin,
        admin_email=admin_email,
        manager=manager,
        manager_email=email,
        project=project,
        plan=plan,
        engine=db_engine,
    )


def approved(case, **changes):
    client = case["client"]
    sign_in(client, case["manager_email"])
    response = submit(client, payload(case["project"], **changes))
    assert response.status_code == 201, response.text
    record = response.json()
    sign_in(client, case["admin_email"])
    response = send(
        client,
        f"/reimbursements/{record['id']}/approval",
        dict(client_token=str(uuid.uuid4()), decision="ACCEPT"),
    )
    assert response.status_code == 201, response.text
    return record


def queue(case, record):
    response = send(case["client"], f"/accountant/requests/{record['id']}/queue", case["plan"])
    assert response.status_code == 201, response.text
    return response.json()


def evidence(case, record):
    response = case["client"].post(
        f"/api/accountant/requests/{record['id']}/evidence",
        files={"document": ("bank.pdf", b"%PDF-bank-original", "application/pdf")},
        headers={"X-CSRF-Token": case["client"].cookies.get("npanel_csrf", "")},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def settlement(case, record):
    return dict(
        evidence_id=evidence(case, record),
        paid_on="2026-12-08",
        accounting_date="2026-12-08",
        bank_reference="WB/1/2026",
        confirmed=True,
    )


def test_approved_request_draft_post_export_and_real_settlement_are_separate(accounting_case):
    case = accounting_case
    client = case["client"]
    record = approved(case)
    assert [r["id"] for r in client.get("/api/accountant/requests?kind=REIMBURSEMENT").json()] == [
        record["id"]
    ]
    preview = send(client, f"/accountant/requests/{record['id']}/preview", case["plan"])
    assert preview.status_code == 200, preview.text
    assert [line["side"] for line in preview.json()["lines"]] == ["DEBIT", "CREDIT"]
    item = queue(case, record)
    assert not item["posted"] and item["entry_num"] is None
    assert client.get("/api/accountant/queue/count").json()["count"] == 1
    assert client.get("/api/accountant/requests?kind=REIMBURSEMENT").json() == []
    batch = dict(
        client_token=str(uuid.uuid4()),
        queue_ids=[item["id"]],
        payment_date="2026-12-20",
        sender_name="Fundacja MUN",
        sender_address="Warszawa",
        confirmed=True,
    )
    assert send(client, "/accountant/exports", batch).status_code == 409
    posted = send(client, f"/accountant/queue/{item['id']}/post", {"confirmed": True})
    assert posted.status_code == 200, posted.text
    assert posted.json()["posted"] and posted.json()["entry_num"]
    # Retry posting assigns neither another number nor a second entry.
    assert (
        send(client, f"/accountant/queue/{item['id']}/post", {"confirmed": True}).json()[
            "entry_num"
        ]
        == posted.json()["entry_num"]
    )
    exported = send(client, "/accountant/exports", batch)
    assert exported.status_code == 201, exported.text
    assert send(client, "/accountant/exports", batch).json()["id"] == exported.json()["id"]
    download = client.get(exported.json()["url"])
    fields = download.content.decode("iso8859-2").strip().split(",")
    assert fields[0] == "110" and fields[2] == "12345" and fields[14] == '"51"'
    assert b"\r\n" in download.content
    batch["client_token"] = str(uuid.uuid4())
    assert send(client, "/accountant/exports", batch).status_code == 409
    # Export must not create cash movements or mark a request paid.
    with Session(case["engine"]) as db:
        assert db.scalar(select(func.count()).select_from(JournalEntry)) == 1
        assert not db.get(RequestResolution, uuid.UUID(record["id"]))
    assert client.get(f"/api/reimbursements/{record['id']}").json()["status"] == "IN_PROGRESS"
    paid = send(client, f"/accountant/queue/{item['id']}/settle", settlement(case, record))
    assert paid.status_code == 200, paid.text
    assert paid.json()["entry_num"] != posted.json()["entry_num"]
    assert client.get("/api/accountant/queue/count").json()["count"] == 0
    assert client.get(f"/api/reimbursements/{record['id']}").json()["status"] == "COMPLETED"
    assert (
        send(client, f"/accountant/queue/{item['id']}/settle", settlement_body()).status_code == 422
    )
    with Session(case["engine"]) as db:
        entries = list(db.scalars(select(JournalEntry)))
        assert len(entries) == 2 and all(e.status == "POSTED" for e in entries)
        lines = list(db.scalars(select(JournalLine)))
        assert sum(line.amount for line in lines if line.side == "DEBIT") == Decimal("246.90")
        assert (
            len([line for line in lines if str(line.account_id) == case["plan"]["bank_account_id"]])
            == 1
        )
    sign_in(client, case["manager_email"])
    history = client.get(f"/api/reimbursements/{record['id']}/messages").json()
    assert history["status"] == "COMPLETED" and any(
        e["status"] == "COMPLETED" for e in history["events"]
    )
    assert client.get(exported.json()["url"]).status_code == 403


def settlement_body():
    return dict(
        paid_on="2026-12-08",
        accounting_date="2026-12-08",
        bank_reference="WB/1/2026",
        confirmed=True,
    )


def test_accountant_reject_notifies_requester_and_requires_reason(accounting_case):
    case = accounting_case
    record = approved(case)
    path = f"/accountant/requests/{record['id']}/reject"
    assert send(case["client"], path, {"reason": " "}).status_code == 422
    assert send(case["client"], path, {"reason": "Błędny nabywca"}).status_code == 200
    sign_in(case["client"], case["manager_email"])
    result = case["client"].get(f"/api/reimbursements/{record['id']}/messages").json()
    assert result["status"] == "CLOSED"
    assert "Błędny nabywca" in result["events"][-1]["body"]
    assert case["client"].get("/api/messages/unread").json()["unread_count"] > 0
    assert send(case["client"], path, {"reason": "Other"}).status_code == 403


def test_no_processing_before_approval_or_by_manager(accounting_case):
    case = accounting_case
    client = case["client"]
    sign_in(client, case["manager_email"])
    record = submit(client, payload(case["project"])).json()
    assert client.get("/api/accountant/queue").status_code == 403
    assert (
        send(client, f"/accountant/requests/{record['id']}/queue", case["plan"]).status_code == 403
    )
    sign_in(client, case["admin_email"])
    assert client.get("/api/accountant/requests?kind=REIMBURSEMENT").json() == []
    assert (
        send(client, f"/accountant/requests/{record['id']}/queue", case["plan"]).status_code == 409
    )


@pytest.mark.parametrize(
    "change,code",
    [
        ({"currency": "EUR"}, "accounting_manual_required"),
        ({"amount": "100.00"}, "accounting_manual_required"),
        ({"evidence_kind": "KSEF", "ksef_number": None}, "ksef_source_required"),
    ],
)
def test_unsafe_automatic_templates_fail_closed(accounting_case, change, code):
    case = accounting_case
    # Metadata-only evidence cannot retain a file.
    if change.get("evidence_kind") == "KSEF":
        client = case["client"]
        sign_in(client, case["manager_email"])
        response = submit(client, payload(case["project"], **change), content=None)
        assert response.status_code == 201, response.text
        record = response.json()
        sign_in(client, case["admin_email"])
        send(
            client,
            f"/reimbursements/{record['id']}/approval",
            {"client_token": str(uuid.uuid4()), "decision": "ACCEPT"},
        )
    else:
        record = approved(case, **change)
    result = send(case["client"], f"/accountant/requests/{record['id']}/preview", case["plan"])
    assert result.status_code == 409 and result.json()["detail"] == code


def test_closed_periods_immutable_plans_and_duplicate_invoice(accounting_case):
    case = accounting_case
    record = approved(case)
    item = queue(case, record)
    with Session(case["engine"]) as db:
        db.add(AccountingPeriodLock(month=date(2026, 12, 1), created_by=case["admin"]))
        db.commit()
    result = send(case["client"], f"/accountant/queue/{item['id']}/post", {"confirmed": True})
    assert result.status_code == 409 and result.json()["detail"] == "accounting_date_unavailable"
    with Session(case["engine"]) as db:
        with pytest.raises(DBAPIError):
            db.execute(update(AccountingQueue).values(payment_encrypted="changed"))
            db.commit()
        db.rollback()
    duplicate = approved(case)
    result = send(case["client"], f"/accountant/requests/{duplicate['id']}/queue", case["plan"])
    assert result.status_code == 409
    with Session(case["engine"]) as db:
        assert db.scalar(select(func.count()).select_from(AccountingQueue)) == 1


def test_blik_can_settle_manually_but_never_export(accounting_case):
    case = accounting_case
    payout = dict(method="BLIK", beneficiary_name="Jan Kowalski", phone="+48500100200")
    record = approved(case, payout=payout)
    case["plan"]["payment"] = payout
    item = queue(case, record)
    assert (
        send(
            case["client"], f"/accountant/queue/{item['id']}/post", {"confirmed": True}
        ).status_code
        == 200
    )
    export = send(
        case["client"],
        "/accountant/exports",
        dict(
            client_token=str(uuid.uuid4()),
            queue_ids=[item["id"]],
            payment_date="2026-12-20",
            sender_name="Fundacja",
            sender_address="Warszawa",
            confirmed=True,
        ),
    )
    assert export.status_code == 409
    assert (
        send(
            case["client"], f"/accountant/queue/{item['id']}/settle", settlement(case, record)
        ).status_code
        == 200
    )


def test_manual_requires_posted_matching_entries_and_retained_payment_evidence(accounting_case):
    case = accounting_case
    record = approved(case)
    body = settlement(case, record)
    body.update(recognition_entry_id=str(uuid.uuid4()), payment_entry_id=str(uuid.uuid4()))
    path = f"/accountant/requests/{record['id']}/manual"
    assert send(case["client"], path, body).status_code == 422
    with Session(case["engine"]) as db:
        row = db.get(ReimbursementRequest, uuid.UUID(record["id"]))
        actor = db.get(User, case["admin"])
        expense, liability, bank = (
            uuid.UUID(case["plan"][key])
            for key in ("expense_account_id", "liability_account_id", "bank_account_id")
        )
        recognition = make_entry(
            db,
            actor,
            row,
            date(2026, 12, 4),
            date(2026, 12, 4),
            row.document_number,
            row.title,
            expense,
            liability,
        )
        post_entry(db, recognition.id, actor.id)
        payment = make_entry(
            db,
            actor,
            row,
            date(2026, 12, 8),
            date(2026, 12, 8),
            "WB/1/2026",
            "Payment",
            liability,
            bank,
        )
        post_entry(db, payment.id, actor.id)
        body.update(recognition_entry_id=str(recognition.id), payment_entry_id=str(payment.id))
        db.commit()
    assert send(case["client"], path, {**body, "bank_reference": "wrong"}).status_code == 422
    result = send(case["client"], path, body)
    assert result.status_code == 200, result.text
    with Session(case["engine"]) as db:
        assert db.scalar(select(func.count()).select_from(JournalEntry)) == 2
        stored = db.get(BankEvidence, uuid.UUID(body["evidence_id"]))
        assert b"%PDF-bank-original" not in case["store"].data[stored.object_key]
    download = case["client"].get(f"/api/accountant/evidence/{body['evidence_id']}")
    assert download.status_code == 200 and download.content == b"%PDF-bank-original"


def test_elixir_uses_decimal_cents_iso_encoding_and_rejects_injection():
    body = dict(
        source_account=ACCOUNT,
        bank_account=ACCOUNT,
        beneficiary_name="Łukasz Śliwa",
        recipient_address="Łódź",
        title="Zwrot za catering",
        amount="10.01",
        reference="ABC123",
    )
    result = elixir.render([body], date(2026, 12, 9), "Fundacja", "Warszawa")
    assert result.decode("iso8859-2").startswith("110,20261209,1001,")
    assert "Łukasz Śliwa" in result.decode("iso8859-2")
    from app.auth.security import AuthError

    for title in ['Injected"title', "Injected\nline", "pipe|value", "🙂", "x" * 141]:
        with pytest.raises(AuthError):
            elixir.render([{**body, "title": title}], date(2026, 12, 9), "Fundacja", "Warszawa")


def test_runtime_role_can_post_export_and_settle_without_mutating_originals(
    accounting_case, settings
):
    from pathlib import Path

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text

    from app.main import create_app
    from tests.test_auth import ORIGIN

    case = accounting_case
    record = approved(case)
    role = "accounting_runtime_" + uuid.uuid4().hex
    with case["engine"].begin() as connection:
        schema = connection.scalar(text("SELECT current_schema()"))
        connection.execute(text(f'CREATE ROLE "{role}" NOLOGIN NOSUPERUSER'))
        grants = (Path(__file__).parents[1] / "deployment/runtime-grants.sql").read_text()
        connection.exec_driver_sql(
            grants.replace("SCHEMA public", f'SCHEMA "{schema}"').replace(
                ':"runtime_role"', f'"{role}"'
            )
        )
    runtime = create_engine(
        case["engine"].url, connect_args={"options": f"-csearch_path={schema} -crole={role}"}
    )
    try:
        application = create_app(settings, runtime, icon_store=case["store"])
        application.exception_handlers.pop(DBAPIError, None)
        with TestClient(
            application,
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
        ) as client:
            sign_in(client, case["admin_email"])
            created_account = send(
                client,
                "/accountant/accounts",
                {"code": "403-99", "name": "Test account", "type": "EXPENSE"},
            )
            assert created_account.status_code == 201, created_account.text
            account_id = created_account.json()["id"]
            configured = send(
                client,
                f"/accountant/accounts/{account_id}",
                {
                    "code": "403-99",
                    "name": "Test account",
                    "type": "EXPENSE",
                    "description": "Reviewed usage",
                    "classification": None,
                    "is_configured": True,
                },
                method="PUT",
            )
            assert configured.status_code == 200, configured.text
            report = client.get(
                "/api/accountant/trial-balance",
                params={"start": "2026-01-01", "end": "2026-12-31", "year_start": "2026-01-01"},
            )
            assert report.status_code == 200 and report.json()["balanced"]
            working = {**case, "client": client}
            item = queue(working, record)
            assert (
                send(
                    client, f"/accountant/queue/{item['id']}/post", {"confirmed": True}
                ).status_code
                == 200
            )
            body = settlement(working, record)
            response = send(client, f"/accountant/queue/{item['id']}/settle", body)
            assert response.status_code == 200, response.text
        with runtime.begin() as connection:
            with pytest.raises(DBAPIError):
                connection.execute(text("DELETE FROM request_resolutions"))
        with runtime.begin() as connection:
            with pytest.raises(DBAPIError):
                connection.execute(text("UPDATE journal_entries SET status='DRAFT'"))
    finally:
        runtime.dispose()
        with case["engine"].begin() as connection:
            connection.execute(text(f'DROP OWNED BY "{role}"'))
            connection.execute(text(f'DROP ROLE "{role}"'))


def test_queue_draft_rejection_preserves_history_without_posting(accounting_case):
    case = accounting_case
    record = approved(case)
    item = queue(case, record)
    result = send(
        case["client"],
        f"/accountant/requests/{record['id']}/reject",
        {"reason": "Nieprawidłowa klasyfikacja"},
    )
    assert result.status_code == 200, result.text
    assert case["client"].get("/api/accountant/queue/count").json()["count"] == 0
    with Session(case["engine"]) as db:
        assert db.get(AccountingQueue, uuid.UUID(item["id"]))
        assert db.get(JournalEntry, uuid.UUID(item["entry_id"])).status == "DRAFT"


def test_ledger_trigger_blocks_posting_closed_month_even_without_api(accounting_case):
    case = accounting_case
    record = approved(case)
    item = queue(case, record)
    with Session(case["engine"]) as db:
        db.add(AccountingPeriodLock(month=date(2026, 12, 1), created_by=case["admin"]))
        db.commit()
        with pytest.raises(DBAPIError, match="Accounting period is closed"):
            post_entry(db, uuid.UUID(item["entry_id"]), case["admin"])
        db.rollback()
        assert db.get(JournalEntry, uuid.UUID(item["entry_id"])).entry_num is None


def test_preview_and_invalid_account_classification_cannot_mutate(accounting_case):
    case = accounting_case
    record = approved(case)
    invalid = send(
        case["client"],
        "/accountant/accounts",
        {"code": "402-99", "name": "Expense", "type": "EXPENSE", "classification": "CASH"},
    )
    assert invalid.status_code == 422
    assert (
        send(case["client"], "/auth/preview", {"user_id": str(case["manager"])}).status_code == 200
    )
    assert (
        send(case["client"], f"/accountant/requests/{record['id']}/queue", case["plan"]).json()[
            "detail"
        ]
        == "preview_read_only"
    )
