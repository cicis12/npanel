import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.reimbursements.validation import Payout


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Plan(Input):
    expense_account_id: uuid.UUID
    liability_account_id: uuid.UUID
    bank_account_id: uuid.UUID
    operation_date: date
    accounting_date: date
    due_date: date
    payment: Payout
    payment_title: str = Field(min_length=1, max_length=140)
    recipient_address: str = Field(min_length=1, max_length=70)
    source_account: str = Field(min_length=26, max_length=34)
    evidence_checked: Literal[True]
    ordinary_expense: Literal[True]


class Confirmation(Input):
    confirmed: Literal[True]


class Rejection(Input):
    reason: str = Field(min_length=1, max_length=5000, pattern=r"\S")


class Export(Input):
    client_token: uuid.UUID
    queue_ids: list[uuid.UUID] = Field(min_length=1, max_length=5000)
    payment_date: date
    sender_name: str = Field(min_length=1, max_length=70)
    sender_address: str = Field(min_length=1, max_length=70)
    confirmed: Literal[True]


class Settlement(Input):
    evidence_id: uuid.UUID
    paid_on: date
    accounting_date: date
    bank_reference: str = Field(min_length=1, max_length=250, pattern=r"\S")
    confirmed: Literal[True]


class Manual(Settlement):
    recognition_entry_id: uuid.UUID
    payment_entry_id: uuid.UUID


class AccountCreation(Input):
    code: str = Field(pattern=r"^[0-9]{3}(-[0-9]+)*$", max_length=50)
    name: str = Field(min_length=1, max_length=250, pattern=r"\S")
    type: Literal["ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE"]
    classification: Literal["CASH", "PAYABLE"] | None = None
