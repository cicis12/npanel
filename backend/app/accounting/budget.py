"""Read-only cash allocation and outstanding-invoice projections from posted books."""

import re
import unicodedata
import uuid
from datetime import UTC, date
from decimal import Decimal, localcontext
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounting.models import (
    BudgetAccount,
    EntryStatus,
    FiscalAccount,
    InvoiceLedgerLink,
    JournalEntry,
    JournalLine,
    PayableInvoice,
    Project,
    Side,
)
from app.auth import service
from app.auth.security import AuthError

ZERO = Decimal("0.00")


def normalized(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold().replace("ł", "l"))
    return "".join(char for char in value if not unicodedata.combining(char))


def matches(query: str, text: str) -> bool:
    """Accent-insensitive substrings and typo-tolerant word matching; no extra DB extension."""
    text = normalized(text)
    words = re.findall(r"\w+", text)
    for term in normalized(query).split():
        if term in text:
            continue
        if len(term) < 4 or not any(
            abs(len(term) - len(word)) <= 2
            and SequenceMatcher(None, term, word[:200], autojunk=False).ratio() >= 0.74
            for word in words
        ):
            return False
    return True


def scope_filter(db: Session, actor, scope: str):
    if scope in {"projects", "general", "foundation"}:
        service.require_accounting(db, actor)
        if scope == "projects":
            return JournalLine.project_id.is_not(None)
        if scope == "general":
            return JournalLine.project_id.is_(None)
        return True
    try:
        project_id = uuid.UUID(scope)
    except ValueError as error:
        raise AuthError("invalid_budget_scope", 422) from error
    service.require_project(db, actor, project_id)
    return JournalLine.project_id == project_id


def money(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), "f")


def report(
    db: Session, actor, scope: str, as_of: date, query="", offset=0, limit=50, unpaid_only=False
):
    where = scope_filter(db, actor, scope)  # Authorize before querying or searching financial data.
    kinds = {item.account_id: item.kind for item in db.scalars(select(BudgetAccount))}
    cash_configured = "CASH" in kinds.values()
    payable_configured = "PAYABLE" in kinds.values()
    records = db.execute(
        select(JournalLine, JournalEntry, FiscalAccount, Project, PayableInvoice)
        .join(JournalEntry, JournalEntry.id == JournalLine.journal_entry_id)
        .join(FiscalAccount, FiscalAccount.id == JournalLine.account_id)
        .outerjoin(Project, Project.id == JournalLine.project_id)
        .outerjoin(InvoiceLedgerLink, InvoiceLedgerLink.line_id == JournalLine.id)
        .outerjoin(PayableInvoice, PayableInvoice.id == InvoiceLedgerLink.invoice_id)
        .where(
            JournalEntry.status == EntryStatus.POSTED,
            JournalEntry.accounting_date <= as_of,
            JournalLine.account_id.in_(kinds),
            where,
        )
        .order_by(JournalEntry.accounting_date, JournalEntry.journal_position, JournalLine.id)
    ).all()
    events = {}
    invoices = {}
    entry_invoices = {}
    unmatched = 0
    # NUMERIC(20,2) totals and aggregation must not inherit Decimal's default 28-digit limit.
    with localcontext() as context:
        context.prec = 64
        for line, entry, account, project, invoice in records:
            if kinds[line.account_id] == "CASH":
                event = events.setdefault(
                    entry.id,
                    {
                        "id": str(entry.id),
                        "entry_num": entry.entry_num,
                        "accounting_date": entry.accounting_date.isoformat(),
                        "posted_at": entry.posted_at.astimezone(UTC).isoformat(),
                        "document_reference": entry.document_reference,
                        "description": entry.description,
                        "change": ZERO,
                        "lines": [],
                    },
                )
                event["change"] += line.amount if line.side == Side.DEBIT else -line.amount
                event["lines"].append(
                    {
                        "account_code": account.code,
                        "account_name": account.name,
                        "project_id": str(project.id) if project else None,
                        "project_name": project.name if project else None,
                        "project_code": project.code if project else None,
                        "side": line.side,
                        "currency": line.currency,
                        "amount_currency": str(line.amount_currency),
                        "amount": money(line.amount),
                        "exchange_rate": str(line.exchange_rate),
                        "rate_date": line.rate_date.isoformat(),
                        "rate_reference": line.rate_reference,
                    }
                )
            elif invoice is None:
                unmatched += 1
            else:
                entry_invoices.setdefault(entry.id, {})[invoice.id] = invoice
                item = invoices.setdefault(
                    invoice.id,
                    {
                        "id": str(invoice.id),
                        "number": invoice.number,
                        "supplier_name": invoice.supplier_name,
                        "currency": invoice.currency,
                        "due_date": invoice.due_date.isoformat(),
                        "posted_at": entry.posted_at.astimezone(UTC).isoformat(),
                        "accounting_date": entry.accounting_date.isoformat(),
                        "source_credit": False,
                        "outstanding": ZERO,
                        "amount_currency": ZERO,
                    },
                )
                stamp = entry.posted_at.astimezone(UTC).isoformat()
                if line.side == Side.CREDIT and (
                    not item["source_credit"] or stamp < item["posted_at"]
                ):
                    item["posted_at"] = stamp
                    item["accounting_date"] = entry.accounting_date.isoformat()
                    item["source_credit"] = True
                sign = 1 if line.side == Side.CREDIT else -1
                item["outstanding"] += sign * line.amount
                item["amount_currency"] += sign * line.amount_currency
        balance, increases, decreases = ZERO, ZERO, ZERO
        rows = []
        for event in events.values():
            change = event["change"]
            balance += change
            increases += max(change, ZERO)
            decreases += max(-change, ZERO)
            event["change"] = money(change)
            event["balance_after"] = money(balance)
            event["direction"] = (
                "increase" if change > 0 else "decrease" if change < 0 else "internal"
            )
            rows.append(event)
        unpaid, invoice_rows, inconsistent = ZERO, [], 0
        for item in invoices.values():
            item.pop("source_credit", None)
            amount, original = item["outstanding"], item["amount_currency"]
            mismatch = (amount > 0) != (original > 0) or (amount == 0) != (original == 0)
            # Overpayments are not new cash; do not turn them into available funds.
            if amount < 0 and original < 0:
                mismatch = False
            if mismatch:
                inconsistent += 1
            if amount > 0 or original > 0 or mismatch:
                unpaid += max(amount, ZERO)
                item["outstanding"] = money(amount)
                item["amount_currency"] = str(original)
                item["needs_review"] = mismatch
                invoice_rows.append(item)
        activity = []
        for entry_id, event in events.items():
            linked = entry_invoices.get(entry_id, {})
            activity.append(
                {
                    "id": "cash:" + event["id"],
                    "name": ", ".join(sorted({doc.supplier_name for doc in linked.values()}))
                    if linked
                    else event["description"],
                    "document_number": ", ".join(sorted({doc.number for doc in linked.values()}))
                    if linked
                    else event["document_reference"],
                    "posted_at": event["posted_at"],
                    "accounting_date": event["accounting_date"],
                    "change": event["change"],
                    "status": "PAID",
                    "kind": "CASH",
                    "needs_review": False,
                    "search_text": " ".join(
                        [
                            event["description"],
                            event["entry_num"],
                            *[
                                line["account_code"] + " " + (line["project_name"] or "")
                                for line in event["lines"]
                            ],
                        ]
                    ),
                }
            )
        for item in invoice_rows:
            activity.append(
                {
                    "id": "invoice:" + item["id"],
                    "name": item["supplier_name"],
                    "document_number": item["number"],
                    "posted_at": item["posted_at"],
                    "accounting_date": item["accounting_date"],
                    "change": money(-Decimal(item["outstanding"])),
                    "status": "UNPAID",
                    "kind": "INVOICE",
                    "needs_review": item["needs_review"],
                    "search_text": item["currency"],
                }
            )
        # One chronological feed. Pending rows are forecasts and never change posted cash.
        activity.sort(key=lambda row: (row["posted_at"], row["id"]))
        filtered_activity = [
            item
            for item in activity
            if (not unpaid_only or item["status"] == "UNPAID")
            and matches(
                query,
                " ".join(
                    (
                        item["name"],
                        item["document_number"],
                        item["accounting_date"],
                        item["posted_at"],
                        item["change"],
                        item["search_text"],
                    )
                ),
            )
        ]
        for item in activity:
            item.pop("search_text")
        complete = cash_configured and payable_configured and unmatched == 0 and inconsistent == 0
        rows.reverse()
        found = [
            row
            for row in rows
            if matches(
                query,
                " ".join(
                    [
                        row["entry_num"],
                        row["document_reference"],
                        row["description"],
                        row["accounting_date"],
                        row["change"],
                        *[
                            " ".join(
                                str(line.get(key) or "")
                                for key in (
                                    "project_name",
                                    "project_code",
                                    "account_code",
                                    "account_name",
                                    "currency",
                                    "amount_currency",
                                    "rate_reference",
                                )
                            )
                            for line in row["lines"]
                        ],
                    ]
                ),
            )
        ]
        return {
            "scope": scope,
            "as_of": as_of.isoformat(),
            "currency": "PLN",
            "cash_configured": cash_configured,
            "payables_configured": payable_configured,
            "balance": money(balance) if cash_configured else None,
            "increases": money(increases) if cash_configured else None,
            "decreases": money(decreases) if cash_configured else None,
            "unpaid_total": money(unpaid)
            if payable_configured and not unmatched and not inconsistent
            else None,
            "projected_balance": money(balance - unpaid) if complete else None,
            "unmatched_payable_lines": unmatched,
            "invoice_reconciliation_issues": inconsistent,
            "projection_complete": complete,
            "activity": filtered_activity[offset : offset + limit],
            "activity_count": len(filtered_activity),
            "history": found[offset : offset + limit],
            "history_count": len(found),
            "offset": offset,
            "limit": limit,
            "unpaid_invoices": sorted(
                invoice_rows, key=lambda row: (row["due_date"], row["number"])
            ),
        }
