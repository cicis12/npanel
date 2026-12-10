import base64
import hashlib
import json
import re
import uuid
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from sqlalchemy import exists, select

from app.accounting.models import (
    AccountType,
    BudgetAccount,
    EntryStatus,
    FiscalAccount,
    InvoiceLedgerLink,
    JournalEntry,
    JournalLine,
    PayableInvoice,
    RateSource,
    Side,
)
from app.accounting.posting import post_entry
from app.approvals import service as approvals
from app.auth import service as auth
from app.auth.models import Role
from app.auth.security import AuthError
from app.processing import elixir
from app.processing.models import (
    AccountingPeriodLock,
    AccountingQueue,
    BankEvidence,
    PaymentExport,
    PaymentExportItem,
    RequestResolution,
)
from app.reimbursements import service as requests
from app.reimbursements.models import ReimbursementRequest
from app.storage import MAX_DOCUMENT_BYTES


def require(db, actor):
    if not auth.roles(db, actor.id) & {Role.ADMIN, Role.ACCOUNTANT}:
        raise AuthError("forbidden", 403)


def today():
    return datetime.now(ZoneInfo("Europe/Warsaw")).date()


def open_date(db, value):
    if value > today() or db.get(AccountingPeriodLock, value.replace(day=1)):
        raise AuthError("accounting_date_unavailable", 409)


def active_request(db, actor, request_id):
    require(db, actor)
    row = requests.required_request(db, actor, request_id)
    if approvals.phase(db, approvals.workflow_for(db, row)) != "IN_PROGRESS":
        raise AuthError("processing_not_available", 409)
    return row


def notice(db, settings, actor, row, message, status="IN_PROGRESS"):
    update = approvals.event(db, settings, row, actor.id, "STATUS", status, body=message)
    approvals.deliver(db, update, "INFO", user_id=row.requester_id)
    auth.audit(db, "accountant_request_updated", actor, reference_id=row.id)


def account(db, account_id, kind):
    row = db.get(FiscalAccount, account_id)
    if row and not row.is_configured:
        raise AuthError("account_details_not_set", 409)
    if not row or row.type != kind:
        raise AuthError("accounting_account_invalid", 422)
    return row


def plan(db, settings, actor, row, body):
    if (
        row.currency != "PLN"
        or row.document_currency != "PLN"
        or row.amount != row.document_gross_amount
    ):
        raise AuthError("accounting_manual_required", 409)
    if row.evidence_kind == "KSEF":
        # Lookup metadata is not the source invoice. No fake KSeF match/verification.
        raise AuthError("ksef_source_required", 409)
    if body.operation_date > today():
        raise AuthError("accounting_date_unavailable", 422)
    open_date(db, body.accounting_date)
    expense = account(db, body.expense_account_id, AccountType.EXPENSE)
    liability = account(db, body.liability_account_id, AccountType.LIABILITY)
    bank = account(db, body.bank_account_id, AccountType.ASSET)
    if not db.scalar(
        select(exists().where(BudgetAccount.account_id == bank.id, BudgetAccount.kind == "CASH"))
    ):
        raise AuthError("accounting_bank_not_classified", 422)
    if not db.scalar(
        select(
            exists().where(
                BudgetAccount.account_id == liability.id, BudgetAccount.kind == "PAYABLE"
            )
        )
    ):
        raise AuthError("accounting_liability_not_classified", 422)
    payment = body.payment.model_dump(mode="json")
    source = elixir.nrb(body.source_account)
    if payment["method"] == "TRANSFER":
        elixir.nrb(payment["bank_account"] or "")
    if payment["method"] == "TRANSFER":
        elixir.render(
            [
                {
                    **payment,
                    "source_account": source,
                    "recipient_address": body.recipient_address,
                    "title": body.payment_title,
                    "reference": "PREVIEW",
                    "amount": str(row.amount),
                }
            ],
            today(),
            "Foundation",
            "Address",
        )
    # Reimburse the verified requester destination; changes require a fresh authorized request.
    if row.request_kind == "REIMBURSEMENT":
        original = json.loads(settings.decrypt(row.payout_encrypted))
        if any(
            payment[key] != original.get(key)
            for key in ("method", "beneficiary_name", "phone", "bank_account")
        ):
            raise AuthError("reimbursement_destination_changed", 409)
    key = settings.digest(
        "accountant-invoice:"
        + json.dumps(
            [
                (row.seller_tax_id or row.seller_name).strip().casefold(),
                row.document_number.strip().casefold(),
                str(row.document_date),
                row.document_currency,
            ]
        )
    )
    if (
        db.scalar(select(AccountingQueue.id).where(AccountingQueue.document_key == key))
        or db.scalar(
            select(PayableInvoice.id).where(
                PayableInvoice.number == row.document_number,
                PayableInvoice.supplier_name == row.seller_name,
            )
        )
        or db.scalar(
            select(JournalEntry.id).where(
                JournalEntry.document_reference == row.document_number,
                JournalEntry.status == EntryStatus.POSTED,
            )
        )
    ):
        raise AuthError("invoice_already_accounted", 409)
    return {
        "document_key": key,
        "expense_account_id": str(expense.id),
        "liability_account_id": str(liability.id),
        "bank_account_id": str(bank.id),
        "amount": str(row.amount),
        "operation_date": str(body.operation_date),
        "accounting_date": str(body.accounting_date),
        "payment": {
            **payment,
            "source_account": source,
            "recipient_address": body.recipient_address,
            "title": body.payment_title,
        },
        "lines": [
            {
                "code": expense.code,
                "name": expense.name,
                "side": "DEBIT",
                "amount": str(row.amount),
            },
            {
                "code": liability.code,
                "name": liability.name,
                "side": "CREDIT",
                "amount": str(row.amount),
            },
        ],
    }


def make_entry(
    db,
    actor,
    row,
    operation_date,
    accounting_date,
    reference,
    description,
    debit,
    credit,
    *,
    document_date=None,
):
    open_date(db, accounting_date)
    entry = JournalEntry(
        document_reference=reference,
        document_date=document_date or row.document_date,
        operation_date=operation_date,
        accounting_date=accounting_date,
        description=description,
        created_by=actor.id,
    )
    db.add(entry)
    db.flush()
    for account_id, side in ((debit, Side.DEBIT), (credit, Side.CREDIT)):
        db.add(
            JournalLine(
                journal_entry_id=entry.id,
                account_id=account_id,
                side=side,
                currency="PLN",
                amount_currency=row.amount,
                exchange_rate=Decimal(1),
                rate_source=RateSource.PLN,
                rate_date=operation_date,
                rate_reference="PLN",
                amount=row.amount,
                project_id=row.project_id,
            )
        )
    db.flush()
    return entry


def enqueue(db, settings, actor, row, body):
    existing = db.scalar(select(AccountingQueue).where(AccountingQueue.request_id == row.id))
    if existing:
        raise AuthError("request_already_queued", 409)
    draft = plan(db, settings, actor, row, body)
    entry = make_entry(
        db,
        actor,
        row,
        body.operation_date,
        body.accounting_date,
        row.document_number,
        row.title,
        body.expense_account_id,
        body.liability_account_id,
    )
    invoice = PayableInvoice(
        number=row.document_number,
        supplier_name=row.seller_name,
        currency="PLN",
        due_date=body.due_date,
        created_by=actor.id,
    )
    db.add(invoice)
    db.flush()
    liability_line = db.scalar(
        select(JournalLine).where(
            JournalLine.journal_entry_id == entry.id, JournalLine.side == Side.CREDIT
        )
    )
    db.add(InvoiceLedgerLink(line_id=liability_line.id, invoice_id=invoice.id, created_by=actor.id))
    queue = AccountingQueue(
        request_id=row.id,
        document_key=draft["document_key"],
        entry_id=entry.id,
        invoice_id=invoice.id,
        liability_account_id=body.liability_account_id,
        bank_account_id=body.bank_account_id,
        payment_encrypted=settings.encrypt(json.dumps(draft["payment"])),
        created_by=actor.id,
    )
    db.add(queue)
    db.flush()
    notice(
        db,
        settings,
        actor,
        row,
        "Wniosek dodano do kolejki. Dekret oczekuje na ostateczne zaksięgowanie.",
    )
    return queue


def queued(db, actor, queue_id):
    require(db, actor)
    queue = db.get(AccountingQueue, queue_id)
    if not queue:
        raise AuthError("resource_not_found", 404)
    row = active_request(db, actor, queue.request_id)
    return queue, row


def queue_view(db, settings, queue):
    entry = db.get(JournalEntry, queue.entry_id)
    export = db.get(PaymentExportItem, queue.id)
    payment = json.loads(settings.decrypt(queue.payment_encrypted))
    return {
        "id": str(queue.id),
        "request": requests.view(db, settings, db.get(ReimbursementRequest, queue.request_id)),
        "entry_id": str(entry.id),
        "entry_num": entry.entry_num,
        "posted": entry.status == EntryStatus.POSTED,
        "payment": payment,
        "export_id": str(export.export_id) if export else None,
        "accounting_date": str(entry.accounting_date),
        "lines": [
            {
                "code": db.get(FiscalAccount, line.account_id).code,
                "side": line.side,
                "amount": str(line.amount),
            }
            for line in entry.lines
        ],
    }


def post_recognition(db, settings, actor, queue, row):
    entry = db.get(JournalEntry, queue.entry_id)
    if entry.status == EntryStatus.POSTED:
        return entry
    open_date(db, entry.accounting_date)
    for line in entry.lines:
        account(
            db,
            line.account_id,
            AccountType.EXPENSE if line.side == Side.DEBIT else AccountType.LIABILITY,
        )
    entry = post_entry(db, entry.id, actor.id)
    notice(
        db,
        settings,
        actor,
        row,
        f"Zaksięgowano koszt i zobowiązanie: {entry.entry_num}. "
        "Płatność nie została jeszcze potwierdzona.",
    )
    return entry


def export_payments(db, settings, actor, body):
    require(db, actor)
    digest = settings.digest("elixir:" + body.model_dump_json())
    previous = db.scalar(
        select(PaymentExport).where(PaymentExport.client_token == body.client_token)
    )
    if previous:
        if previous.request_hash != digest:
            raise AuthError("submission_changed", 409)
        return previous
    if body.payment_date < today() or len(set(body.queue_ids)) != len(body.queue_ids):
        raise AuthError("invalid_request", 422)
    items = []
    for queue_id in body.queue_ids:
        queue, row = queued(db, actor, queue_id)
        payment = json.loads(settings.decrypt(queue.payment_encrypted))
        if db.get(JournalEntry, queue.entry_id).status != EntryStatus.POSTED:
            raise AuthError("recognition_required", 409)
        if payment["method"] != "TRANSFER" or db.get(PaymentExportItem, queue.id):
            raise AuthError("payment_export_unavailable", 409)
        items.append({**payment, "amount": str(row.amount), "reference": queue.id.hex[:16]})
    content = elixir.render(items, body.payment_date, body.sender_name, body.sender_address)
    batch = PaymentExport(
        client_token=body.client_token,
        request_hash=digest,
        content_encrypted=settings.encrypt(base64.b64encode(content).decode()),
        sha256=hashlib.sha256(content).hexdigest(),
        payment_date=body.payment_date,
        created_by=actor.id,
    )
    db.add(batch)
    db.flush()
    for queue_id in body.queue_ids:
        queue = db.get(AccountingQueue, queue_id)
        db.add(PaymentExportItem(queue_id=queue_id, export_id=batch.id))
        notice(
            db,
            settings,
            actor,
            db.get(ReimbursementRequest, queue.request_id),
            "Wygenerowano plik Elixir-0. Eksport nie potwierdza wykonania płatności.",
        )
    return batch


def settle(db, settings, actor, queue, row, body):
    evidence = require_evidence(db, row, body)
    account(db, queue.liability_account_id, AccountType.LIABILITY)
    account(db, queue.bank_account_id, AccountType.ASSET)
    if db.get(JournalEntry, queue.entry_id).status != EntryStatus.POSTED:
        raise AuthError("recognition_required", 409)
    if body.paid_on > today():
        raise AuthError("accounting_date_unavailable", 422)
    open_date(db, body.accounting_date)
    entry = make_entry(
        db,
        actor,
        row,
        body.paid_on,
        body.accounting_date,
        body.bank_reference,
        "Rozliczenie płatności: " + row.title,
        queue.liability_account_id,
        queue.bank_account_id,
        document_date=body.paid_on,
    )
    entry = post_entry(db, entry.id, actor.id)
    line = db.scalar(
        select(JournalLine).where(
            JournalLine.journal_entry_id == entry.id, JournalLine.side == Side.DEBIT
        )
    )
    db.add(InvoiceLedgerLink(line_id=line.id, invoice_id=queue.invoice_id, created_by=actor.id))
    resolve(db, settings, actor, row, "SETTLED", evidence, queue.entry_id, entry.id)
    return entry


def resolve(db, settings, actor, row, outcome, evidence, recognition=None, payment=None):
    db.add(
        RequestResolution(
            request_id=row.id,
            outcome=outcome,
            recognition_entry_id=recognition,
            payment_entry_id=payment,
            evidence_encrypted=settings.encrypt(evidence),
            created_by=actor.id,
        )
    )
    db.flush()
    status = "CLOSED" if outcome == "REJECTED" else "COMPLETED"
    notice(
        db,
        settings,
        actor,
        row,
        (
            "Księgowość odrzuciła wniosek. Powód: "
            if outcome == "REJECTED"
            else "Potwierdzono zaksięgowanie i rozliczenie płatności. Dowód: "
        )
        + (evidence if outcome == "REJECTED" else json.loads(evidence)["reference"]),
        status,
    )


def reject(db, settings, actor, row, body):
    queue = db.scalar(select(AccountingQueue).where(AccountingQueue.request_id == row.id))
    if queue and db.get(JournalEntry, queue.entry_id).status == EntryStatus.POSTED:
        raise AuthError("queued_request_cannot_reject", 409)
    resolve(db, settings, actor, row, "REJECTED", body.reason)


def manual(db, settings, actor, row, body):
    evidence = require_evidence(db, row, body)
    if body.paid_on > today():
        raise AuthError("accounting_date_unavailable", 422)
    queue = db.scalar(select(AccountingQueue).where(AccountingQueue.request_id == row.id))
    if queue and queue.entry_id != body.recognition_entry_id:
        raise AuthError("manual_evidence_mismatch", 422)
    recognition, payment = (
        db.get(JournalEntry, key) for key in (body.recognition_entry_id, body.payment_entry_id)
    )
    if (
        not recognition
        or not payment
        or any(e.status != EntryStatus.POSTED for e in (recognition, payment))
    ):
        raise AuthError("posted_entries_required", 422)
    if (
        recognition.id == payment.id
        or recognition.document_reference != row.document_number
        or payment.operation_date != body.paid_on
    ):
        raise AuthError("manual_evidence_mismatch", 422)
    if db.scalar(
        select(RequestResolution.request_id).where(
            RequestResolution.recognition_entry_id == recognition.id
        )
    ) or db.scalar(
        select(AccountingQueue.id).where(
            AccountingQueue.entry_id == recognition.id, AccountingQueue.request_id != row.id
        )
    ):
        raise AuthError("invoice_already_accounted", 409)
    if payment.accounting_date != body.accounting_date:
        raise AuthError("manual_evidence_mismatch", 422)
    if db.scalar(
        select(RequestResolution.request_id).where(RequestResolution.payment_entry_id == payment.id)
    ):
        raise AuthError("payment_already_linked", 409)
    # A payment must settle the request's full principal on a classified bank account,
    # and debit the liability credited by the linked recognition. Foreign currencies
    # may have separate FX/fee lines, but principal must match in original currency.
    credits = [
        line
        for line in recognition.lines
        if line.side == Side.CREDIT
        and line.project_id == row.project_id
        and line.currency == row.currency
        and line.amount_currency == row.amount
    ]
    liabilities = {
        line.account_id
        for line in credits
        if db.get(FiscalAccount, line.account_id).type == AccountType.LIABILITY
    }
    debits = [
        line
        for line in payment.lines
        if line.side == Side.DEBIT
        and line.account_id in liabilities
        and line.project_id == row.project_id
        and line.currency == row.currency
        and line.amount_currency == row.amount
    ]
    banks = [
        line
        for line in payment.lines
        if line.side == Side.CREDIT
        and line.project_id == row.project_id
        and line.currency == row.currency
        and line.amount_currency == row.amount
        and (classification := db.get(BudgetAccount, line.account_id))
        and classification.kind == "CASH"
    ]
    if not debits or not banks or payment.document_reference != body.bank_reference:
        raise AuthError("manual_evidence_mismatch", 422)
    resolve(db, settings, actor, row, "MANUAL", evidence, recognition.id, payment.id)


def retain_bank_evidence(db, settings, store, actor, row, upload):
    data = upload.file.read(MAX_DOCUMENT_BYTES + 1)
    if not data or len(data) > MAX_DOCUMENT_BYTES:
        raise AuthError("document_too_large" if data else "empty_document", 422)
    digest = hashlib.sha256(data).hexdigest()
    old = db.scalar(
        select(BankEvidence).where(BankEvidence.request_id == row.id, BankEvidence.sha256 == digest)
    )
    if old:
        return old
    key = f"bank-evidence/{uuid.uuid4().hex}.bin"
    filename = (
        re.sub(
            r"[\x00-\x1f\x7f]",
            "",
            (upload.filename or "bank.bin").replace("\\", "/").split("/")[-1],
        )[:250]
        or "bank.bin"
    )
    evidence = BankEvidence(
        request_id=row.id,
        object_key=key,
        file_name=filename,
        size=len(data),
        sha256=digest,
        created_by=actor.id,
    )
    db.add(evidence)
    db.flush()
    db.info.setdefault("pending_documents", []).append(key)
    store.put(
        key, Fernet(settings.encryption_key.encode()).encrypt(data), "application/octet-stream"
    )
    auth.audit(db, "bank_evidence_uploaded", actor, reference_id=row.id)
    return evidence


def require_evidence(db, row, body):
    evidence = db.get(BankEvidence, body.evidence_id)
    if not evidence or evidence.request_id != row.id:
        raise AuthError("bank_evidence_required", 422)
    return json.dumps(
        {"reference": body.bank_reference, "evidence_id": str(evidence.id)}, ensure_ascii=False
    )
