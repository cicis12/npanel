import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.accounting.models import (
    AccountType,
    ApprovalPolicy,
    EntryStatus,
    FiscalAccount,
    JournalCounter,
    JournalEntry,
    JournalLine,
    Project,
    ProjectApprover,
    RateSource,
    Side,
    User,
)
from app.accounting.posting import post_entry

DAY = date(2026, 12, 4)


def draft(session, *, amount="10.00", credit="10.00", accounting_date=DAY):
    user = User(email=f"{uuid.uuid4().hex}@example.test", display_name="Księgowa")
    debit_account = FiscalAccount(
        is_configured=True, code=f"130-{uuid.uuid4().int}", name="Bank", type=AccountType.ASSET
    )
    credit_account = FiscalAccount(
        is_configured=True, code=f"700-{uuid.uuid4().int}", name="Bilety", type=AccountType.REVENUE
    )
    session.add_all([user, debit_account, credit_account])
    session.flush()
    entry = JournalEntry(
        document_reference="FV/2026/1",
        document_date=DAY,
        operation_date=DAY,
        accounting_date=accounting_date,
        description="Bilety na MUN",
        created_by=user.id,
    )
    session.add(entry)
    session.flush()
    for side, account, value in (
        (Side.DEBIT, debit_account, amount),
        (Side.CREDIT, credit_account, credit),
    ):
        entry.lines.append(
            JournalLine(
                account_id=account.id,
                side=side,
                currency="PLN",
                amount_currency=Decimal(value),
                exchange_rate=Decimal(1),
                rate_source=RateSource.PLN,
                rate_date=DAY,
                rate_reference="PLN",
                amount=Decimal(value),
            )
        )
    session.flush()
    return entry, user


def test_draft_then_post(session):
    entry, user = draft(session)
    assert entry.status == EntryStatus.DRAFT
    assert entry.entry_num is None and entry.posted_at is None
    posted = post_entry(session, entry.id, user.id)
    assert posted.entry_num == "PK/2026/12/1"
    assert posted.journal_position == 1
    assert posted.posted_at.tzinfo is not None
    assert posted.posted_by == user.id


def test_unbalanced_post_rejected(session):
    entry, user = draft(session, credit="9.99")
    with pytest.raises(DBAPIError, match="equal nonzero PLN"):
        post_entry(session, entry.id, user.id)


def test_empty_post_rejected(session):
    entry, user = draft(session)
    entry.lines.clear()
    session.flush()
    with pytest.raises(DBAPIError, match="at least two lines"):
        post_entry(session, entry.id, user.id)


@pytest.mark.parametrize(
    "mutation",
    ["entry_update", "entry_delete", "line_update", "line_delete", "line_insert", "unpost"],
)
def test_posted_data_immutable(session, mutation):
    entry, user = draft(session)
    post_entry(session, entry.id, user.id)
    if mutation == "entry_update":
        statement = (
            update(JournalEntry).where(JournalEntry.id == entry.id).values(description="Changed")
        )
    elif mutation == "entry_delete":
        statement = delete(JournalEntry).where(JournalEntry.id == entry.id)
    elif mutation == "unpost":
        statement = update(JournalEntry).where(JournalEntry.id == entry.id).values(status="DRAFT")
    elif mutation == "line_update":
        statement = (
            update(JournalLine).where(JournalLine.id == entry.lines[0].id).values(side="CREDIT")
        )
    elif mutation == "line_delete":
        statement = delete(JournalLine).where(JournalLine.id == entry.lines[0].id)
    else:
        line = entry.lines[0]
        statement = JournalLine.__table__.insert().values(
            id=uuid.uuid4(),
            journal_entry_id=entry.id,
            account_id=line.account_id,
            side="DEBIT",
            currency="PLN",
            amount_currency=1,
            exchange_rate=1,
            rate_source="PLN",
            rate_date=DAY,
            rate_reference="PLN",
            amount=1,
        )
    with pytest.raises(DBAPIError, match="immutable"):
        session.execute(statement)


def test_rollback_does_not_consume_number(session):
    entry, user = draft(session)
    session.commit()
    post_entry(session, entry.id, user.id)
    session.rollback()
    session.refresh(entry)
    assert entry.status == EntryStatus.DRAFT and entry.entry_num is None
    assert session.scalar(select(JournalCounter.value)) is None
    assert post_entry(session, entry.id, user.id).entry_num == "PK/2026/12/1"


def test_monthly_number_and_continuous_position(session):
    entry1, user1 = draft(session)
    post_entry(session, entry1.id, user1.id)
    entry2, user2 = draft(session, accounting_date=date(2027, 1, 2))
    posted = post_entry(session, entry2.id, user2.id)
    assert posted.entry_num == "PK/2027/01/1"
    assert posted.journal_position == 2


def test_manual_draft_number_rejected(session):
    entry, _ = draft(session)
    with pytest.raises(DBAPIError):
        session.execute(
            update(JournalEntry).where(JournalEntry.id == entry.id).values(entry_num="x")
        )


def test_direct_insert_posted_rejected(session):
    _, user = draft(session)
    session.add(
        JournalEntry(
            document_reference="x",
            document_date=DAY,
            operation_date=DAY,
            accounting_date=DAY,
            description="x",
            created_by=user.id,
            status=EntryStatus.POSTED,
            posted_by=user.id,
        )
    )
    with pytest.raises(DBAPIError, match="unnumbered drafts"):
        session.flush()


def test_wrong_conversion_rejected(session):
    entry, _ = draft(session)
    with pytest.raises(DBAPIError, match="line_pln"):
        session.execute(
            update(JournalLine).where(JournalLine.id == entry.lines[0].id).values(amount=11)
        )


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-1", "0"])
def test_invalid_amounts_rejected(session, value):
    entry, _ = draft(session)
    with pytest.raises(DBAPIError):
        session.execute(
            update(JournalLine)
            .where(JournalLine.id == entry.lines[0].id)
            .values(
                amount=Decimal(value),
                amount_currency=Decimal(value),
            )
        )


def test_future_or_same_day_nbp_rate_rejected(session):
    entry, user = draft(session)
    session.execute(
        update(JournalLine)
        .where(JournalLine.journal_entry_id == entry.id)
        .values(
            currency="EUR",
            rate_source="NBP",
            rate_reference="235/A/NBP/2026",
        )
    )
    with pytest.raises(DBAPIError, match="Exchange-rate date"):
        post_entry(session, entry.id, user.id)


def test_used_account_cannot_be_redefined(session):
    entry, user = draft(session)
    post_entry(session, entry.id, user.id)
    with pytest.raises(DBAPIError, match="cannot be redefined"):
        session.execute(
            update(FiscalAccount)
            .where(FiscalAccount.id == entry.lines[0].account_id)
            .values(type=AccountType.EXPENSE)
        )


def test_project_approvers_and_defaults(session):
    _, user = draft(session)
    second = User(email="second@example.test", display_name="Second")
    project = Project(
        code="MUN26",
        name="MUN 2026",
        start_date=DAY,
        main_admin_id=user.id,
        created_by=user.id,
        approvers=[user, second],
    )
    session.add(project)
    session.flush()
    assert project.approval_policy == ApprovalPolicy.ALL
    assert project.end_date is None
    assert len(project.approvers) == 2
    project.approval_policy = ApprovalPolicy.ANY
    session.commit()


def test_project_invalid_dates_rejected(session):
    _, user = draft(session)
    session.add(
        Project(
            code="MUN",
            name="MUN",
            start_date=DAY,
            end_date=date(2026, 1, 1),
            main_admin_id=user.id,
            created_by=user.id,
        )
    )
    with pytest.raises(DBAPIError, match="project_dates"):
        session.flush()


def test_project_requires_an_approver_at_commit(session):
    _, user = draft(session)
    session.add(
        Project(
            code="MUN",
            name="MUN",
            start_date=DAY,
            main_admin_id=user.id,
            created_by=user.id,
        )
    )
    session.flush()  # Allows project and memberships to be created in one transaction.
    with pytest.raises(DBAPIError, match="at least one approver"):
        session.commit()


def test_removing_last_approver_rejected(session):
    _, user = draft(session)
    project = Project(
        code="MUN",
        name="MUN",
        start_date=DAY,
        main_admin_id=user.id,
        created_by=user.id,
        approvers=[user],
    )
    session.add(project)
    session.commit()
    session.execute(delete(ProjectApprover).where(ProjectApprover.project_id == project.id))
    with pytest.raises(DBAPIError, match="at least one approver"):
        session.commit()


def test_concurrent_posting_numbers_are_unique(db_engine):
    with Session(db_engine) as session:
        e1, u1 = draft(session)
        e2, u2 = draft(session)
        pairs = [(e1.id, u1.id), (e2.id, u2.id)]
        session.commit()

    def post(pair):
        with Session(db_engine) as session:
            entry = post_entry(session, *pair)
            result = (entry.entry_num, entry.journal_position)
            session.commit()
            return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(post, pairs))
    assert sorted(number for number, _ in results) == ["PK/2026/12/1", "PK/2026/12/2"]
    assert sorted(position for _, position in results) == [1, 2]


def test_line_edit_serializes_with_posting(db_engine):
    with Session(db_engine) as session:
        entry, user = draft(session)
        entry_id, user_id, line_id = entry.id, user.id, entry.lines[0].id
        session.commit()
    with Session(db_engine) as editor, Session(db_engine) as poster:
        editor.execute(
            update(JournalLine)
            .where(JournalLine.id == line_id)
            .values(
                amount=11,
                amount_currency=11,
            )
        )
        poster.execute(text("SET LOCAL lock_timeout = '250ms'"))
        with pytest.raises(DBAPIError, match="lock timeout"):
            post_entry(poster, entry_id, user_id)
        poster.rollback()
        editor.commit()
        with pytest.raises(DBAPIError, match="equal nonzero PLN"):
            post_entry(poster, entry_id, user_id)


def test_posting_serializes_with_late_line_edit(db_engine):
    with Session(db_engine) as session:
        entry, user = draft(session)
        entry_id, user_id, line_id = entry.id, user.id, entry.lines[0].id
        session.commit()
    with Session(db_engine) as poster, Session(db_engine) as editor:
        post_entry(poster, entry_id, user_id)
        editor.execute(text("SET LOCAL lock_timeout = '250ms'"))
        with pytest.raises(DBAPIError, match="lock timeout"):
            editor.execute(
                update(JournalLine).where(JournalLine.id == line_id).values(side="CREDIT")
            )
        editor.rollback()
        poster.commit()
        with pytest.raises(DBAPIError, match="immutable"):
            editor.execute(
                update(JournalLine).where(JournalLine.id == line_id).values(side="CREDIT")
            )


@pytest.mark.parametrize("table", ["journal_entries", "journal_lines"])
def test_truncate_rejected(session, table):
    with pytest.raises(DBAPIError, match="Truncating ledger tables"):
        session.execute(text(f"TRUNCATE {table} CASCADE"))


def test_migration_round_trip_empty(db_engine):
    config = Config("alembic.ini")
    with db_engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")
        command.upgrade(config, "head")
        command.check(config)


def test_downgrade_refuses_posted_data(db_engine):
    with Session(db_engine) as session:
        entry, user = draft(session)
        post_entry(session, entry.id, user.id)
        session.commit()
    config = Config("alembic.ini")
    with pytest.raises(DBAPIError, match="Cannot remove the accounting schema"):
        with db_engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "base")
