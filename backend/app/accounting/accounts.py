"""Chart configuration and PLN books derived exclusively from posted journals."""

from decimal import Decimal

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field

from app.accounting.models import BudgetAccount, FiscalAccount, JournalEntry, JournalLine, Side
from app.auth import service as auth
from app.auth.security import AuthError


class AccountDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(pattern=r"^[0-9]{3}(-[0-9]+)*$", max_length=50)
    name: str = Field(min_length=1, max_length=250)
    type: str = Field(pattern="^(ASSET|LIABILITY|EQUITY|REVENUE|EXPENSE)$")
    description: str = Field(default="", max_length=5000)
    classification: str | None = Field(default=None, pattern="^(CASH|PAYABLE)$")
    is_configured: bool


def used(db, account_id):
    return bool(
        db.scalar(
            sa.select(
                sa.exists().where(
                    JournalLine.account_id == account_id,
                    JournalLine.journal_entry_id == JournalEntry.id,
                    JournalEntry.status == "POSTED",
                )
            )
        )
    )


def view(db, row):
    classification = db.get(BudgetAccount, row.id)
    return dict(
        id=str(row.id),
        code=row.code,
        name=row.name,
        type=row.type,
        description=row.description,
        is_configured=row.is_configured,
        used=used(db, row.id),
        classification=classification.kind if classification else None,
    )


def save(db, actor, account_id, body):
    row = db.get(FiscalAccount, account_id)
    if not row:
        raise AuthError("resource_not_found", 404)
    if (body.classification == "CASH" and body.type != "ASSET") or (
        body.classification == "PAYABLE" and body.type != "LIABILITY"
    ):
        raise AuthError("accounting_account_invalid", 422)
    old_class = db.get(BudgetAccount, row.id)
    if used(db, row.id) and (
        body.code != row.code
        or body.name != row.name
        or body.type != row.type
        or not body.is_configured
        or body.classification != (old_class.kind if old_class else None)
    ):
        raise AuthError("posted_account_locked", 409)
    if db.scalar(
        sa.select(FiscalAccount.id).where(
            FiscalAccount.code == body.code, FiscalAccount.id != row.id
        )
    ):
        raise AuthError("account_code_exists", 409)
    row.code, row.name, row.type = body.code, body.name, body.type
    row.description, row.is_configured = body.description, body.is_configured
    if old_class and body.classification is None:
        db.delete(old_class)
    elif old_class:
        old_class.kind = body.classification
    elif body.classification:
        db.add(BudgetAccount(account_id=row.id, kind=body.classification))
    db.flush()
    auth.audit(db, "fiscal_account_configured", actor, reference_id=row.id)
    return view(db, row)


def split(value):
    value = Decimal(value)
    return dict(debit=str(max(value, Decimal(0))), credit=str(max(-value, Decimal(0))))


def period(start, end, year_start=None):
    if start > end or (year_start and year_start > start):
        raise AuthError("invalid_report_period", 422)


def trial_balance(db, start, end, year_start):
    period(start, end, year_start)
    opening_entry = sa.and_(
        JournalEntry.entry_type == "BO", JournalEntry.accounting_date == year_start
    )
    conditions = {
        "opening": sa.or_(JournalEntry.accounting_date < year_start, opening_entry),
        "period_opening": sa.or_(JournalEntry.accounting_date < start, opening_entry),
        "period": sa.and_(JournalEntry.accounting_date >= start, ~opening_entry),
        "ytd": sa.and_(JournalEntry.accounting_date >= year_start, ~opening_entry),
        "closing": sa.true(),
    }
    columns = []
    for key, condition in conditions.items():
        for side in (Side.DEBIT, Side.CREDIT):
            columns.append(
                sa.func.coalesce(
                    sa.func.sum(
                        sa.case(
                            (sa.and_(condition, JournalLine.side == side), JournalLine.amount),
                            else_=0,
                        )
                    ),
                    0,
                ).label(key + "_" + side.value)
            )
    aggregates = {
        item[0]: item._mapping
        for item in db.execute(
            sa.select(JournalLine.account_id, *columns)
            .join(JournalEntry)
            .where(JournalEntry.status == "POSTED", JournalEntry.accounting_date <= end)
            .group_by(JournalLine.account_id)
        )
    }
    result = []
    totals = {key: dict(debit=Decimal(0), credit=Decimal(0)) for key in conditions}
    for account in db.scalars(sa.select(FiscalAccount).order_by(FiscalAccount.code)):
        raw = aggregates.get(account.id, {})
        row = dict(id=str(account.id), code=account.code, name=account.name)
        for key in conditions:
            debit, credit = (Decimal(raw.get(key + "_" + s, 0)) for s in ("DEBIT", "CREDIT"))
            values = (
                dict(debit=str(debit), credit=str(credit))
                if key in {"period", "ytd"}
                else split(debit - credit)
            )
            row[key] = values
            for side in ("debit", "credit"):
                totals[key][side] += Decimal(values[side])
        result.append(row)
    return dict(
        start=str(start),
        end=str(end),
        year_start=str(year_start),
        currency="PLN",
        rows=result,
        totals={
            key: {side: str(value) for side, value in sums.items()} for key, sums in totals.items()
        },
        balanced=all(sums["debit"] == sums["credit"] for sums in totals.values()),
        generated_at=db.scalar(sa.select(sa.func.clock_timestamp())).isoformat(),
    )


def ledger(db, account_id, start, end, offset=0, limit=50):
    period(start, end)
    account = db.get(FiscalAccount, account_id)
    if not account:
        raise AuthError("resource_not_found", 404)
    signed = sa.case(
        (JournalLine.side == Side.DEBIT, JournalLine.amount), else_=-JournalLine.amount
    )
    ordering = (JournalEntry.accounting_date, JournalEntry.journal_position, JournalLine.id)
    query = (
        sa.select(
            JournalLine.id.label("line_id"),
            JournalEntry.accounting_date,
            JournalEntry.journal_position,
            sa.func.sum(signed).over(order_by=ordering, rows=(None, 0)).label("running"),
        )
        .join(JournalEntry)
        .where(
            JournalLine.account_id == account_id,
            JournalEntry.status == "POSTED",
            JournalEntry.accounting_date <= end,
        )
        .subquery()
    )
    page = list(
        db.execute(
            sa.select(query)
            .where(query.c.accounting_date >= start)
            .order_by(
                query.c.accounting_date,
                query.c.journal_position,
                query.c.line_id,
            )
            .offset(offset)
            .limit(limit + 1)
        )
    )
    rows = []
    for item in page[:limit]:
        line = db.get(JournalLine, item.line_id)
        entry = db.get(JournalEntry, line.journal_entry_id)
        rows.append(
            dict(
                id=str(line.id),
                entry_id=str(entry.id),
                entry_num=entry.entry_num,
                journal_position=entry.journal_position,
                accounting_date=str(entry.accounting_date),
                document_date=str(entry.document_date),
                operation_date=str(entry.operation_date),
                description=entry.description,
                document_reference=entry.document_reference,
                side=line.side,
                amount=str(line.amount),
                currency=line.currency,
                amount_currency=str(line.amount_currency),
                exchange_rate=str(line.exchange_rate),
                rate_reference=line.rate_reference,
                balance=split(item.running),
                posted_at=entry.posted_at.isoformat(),
                lines=[
                    dict(
                        code=db.get(FiscalAccount, other.account_id).code,
                        side=other.side,
                        amount=str(other.amount),
                    )
                    for other in entry.lines
                ],
            )
        )
    opening = db.scalar(
        sa.select(sa.func.coalesce(sa.func.sum(signed), 0))
        .join(JournalEntry)
        .where(
            JournalLine.account_id == account_id,
            JournalEntry.status == "POSTED",
            JournalEntry.accounting_date < start,
        )
    )
    return dict(
        account=view(db, account),
        rows=rows,
        opening=split(opening),
        has_more=len(page) > limit,
        offset=offset,
        start=str(start),
        end=str(end),
        currency="PLN",
    )
