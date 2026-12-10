import json
import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.auth.security import AuthError

CURRENCIES = json.loads(Path(__file__).with_name("currencies.json").read_text())["minor_units"]


def nip(value: str) -> str:
    value = re.sub(r"[ -]", "", value.upper()).removeprefix("PL")
    if not re.fullmatch(r"[0-9]{10}", value) or len(set(value)) == 1:
        raise AuthError("invalid_nip", 422)
    if sum(
        int(char) * weight for char, weight in zip(value[:9], (6, 5, 7, 2, 3, 4, 5, 6, 7))
    ) % 11 != int(value[-1]):
        raise AuthError("invalid_nip", 422)
    return value


def iban(value: str) -> str:
    value = re.sub(r"\s", "", value).upper()
    if re.fullmatch(r"[0-9]{26}", value):
        value = "PL" + value
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", value):
        raise AuthError("invalid_bank_account", 422)
    if value.startswith("PL") and not re.fullmatch(r"PL[0-9]{26}", value):
        raise AuthError("invalid_bank_account", 422)
    digits = "".join(
        str(ord(char) - 55) if char.isalpha() else char for char in value[4:] + value[:4]
    )
    if int(digits) % 97 != 1:
        raise AuthError("invalid_bank_account", 422)
    return value


class Payout(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    method: Literal["TRANSFER", "BLIK"]
    beneficiary_name: str = Field(min_length=1, max_length=200)
    phone: str | None = Field(default=None, max_length=30)
    account_format: Literal["IBAN", "OTHER"] = "IBAN"
    bank_account: str | None = Field(default=None, max_length=64)
    bank_country: str | None = Field(default=None, max_length=2)
    bic: str | None = Field(default=None, max_length=11)
    international_details: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def destination(self):
        if self.method == "BLIK":
            value = re.sub(r"[ ()-]", "", self.phone or "")
            if re.fullmatch(r"[0-9]{9}", value):
                value = "+48" + value
            if not re.fullmatch(r"\+[1-9][0-9]{7,14}", value):
                raise AuthError("invalid_blik_phone", 422)
            self.phone = value
            self.bank_account = self.bank_country = self.bic = self.international_details = None
        else:
            self.phone = None
            if self.account_format == "IBAN":
                self.bank_account = iban(self.bank_account or "")
                self.bank_country = self.bank_account[:2]
            else:
                value = self.bank_account or ""
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ./-]{1,63}", value) or not re.fullmatch(
                    r"[A-Z]{2}", (self.bank_country or "").upper()
                ):
                    raise AuthError("invalid_bank_account", 422)
                self.bank_country = self.bank_country.upper()
                if not self.bic or not self.international_details:
                    raise AuthError("international_details_required", 422)
            if self.bic:
                self.bic = self.bic.upper()
                if not re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?", self.bic):
                    raise AuthError("invalid_bic", 422)
        return self


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_token: uuid.UUID
    project_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=250)
    description: str = Field(min_length=1, max_length=5000)
    amount: Decimal = Field(gt=0, max_digits=24, decimal_places=6, allow_inf_nan=False)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    request_kind: Literal["REIMBURSEMENT", "TRANSFER"] = "REIMBURSEMENT"
    paid_on: date | None = None
    personally_paid: bool = False
    payout: Payout | None = None
    evidence_kind: Literal["INVOICE_FILE", "KSEF"]
    document_number: str = Field(min_length=1, max_length=250)
    document_date: date
    seller_name: str = Field(min_length=1, max_length=250)
    seller_tax_id: str | None = Field(default=None, max_length=80)
    buyer_nip: str | None = Field(default=None, max_length=16)
    document_gross_amount: Decimal = Field(
        gt=0, max_digits=24, decimal_places=6, allow_inf_nan=False
    )
    document_currency: str = Field(pattern=r"^[A-Z]{3}$")
    ksef_number: str | None = Field(default=None, max_length=35)

    @field_validator("amount", "document_gross_amount", mode="before")
    @classmethod
    def no_float(cls, value):
        if isinstance(value, float):
            raise AuthError("invalid_money", 422)
        return value

    @model_validator(mode="after")
    def evidence(self):
        for value, code in (
            (self.amount, self.currency),
            (self.document_gross_amount, self.document_currency),
        ):
            if code not in CURRENCIES or value != value.quantize(
                Decimal(1).scaleb(-CURRENCIES[code])
            ):
                raise AuthError("invalid_money", 422)
        today = datetime.now(ZoneInfo("Europe/Warsaw")).date()
        if self.request_kind == "REIMBURSEMENT":
            if not self.personally_paid or self.paid_on is None or self.payout is None:
                raise AuthError("invalid_request", 422)
        elif self.personally_paid or self.paid_on is not None or self.payout is not None:
            raise AuthError("invalid_request", 422)
        if (self.paid_on is not None and self.paid_on > today) or self.document_date > today:
            raise AuthError("future_reimbursement_date", 422)
        if self.payout and self.payout.method == "BLIK" and self.currency != "PLN":
            raise AuthError("blik_pln_only", 422)
        if self.buyer_nip:
            self.buyer_nip = nip(self.buyer_nip)
        if self.evidence_kind == "KSEF":
            self.seller_tax_id = nip((self.seller_tax_id or "").upper())
            if self.ksef_number:
                self.ksef_number = self.ksef_number.upper()
                if (
                    not re.fullmatch(
                        r"[0-9]{10}-[0-9]{8}-[A-F0-9]{12}-[A-F0-9]{2}", self.ksef_number
                    )
                    or self.ksef_number[:10] != self.seller_tax_id
                ):
                    raise AuthError("invalid_ksef_number", 422)
                try:
                    date.fromisoformat(
                        self.ksef_number[11:19][:4]
                        + "-"
                        + self.ksef_number[15:17]
                        + "-"
                        + self.ksef_number[17:19]
                    )
                except ValueError as error:
                    raise AuthError("invalid_ksef_number", 422) from error
        elif self.ksef_number:
            raise AuthError("invalid_request", 422)
        return self
