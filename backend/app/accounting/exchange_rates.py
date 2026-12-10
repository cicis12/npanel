import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext

import httpx

from app.accounting.models import RateSource


@dataclass(frozen=True)
class RateQuote:
    currency: str
    rate: Decimal
    date: date
    source: RateSource
    reference: str


class RateUnavailable(ValueError):
    pass


def pln_amount(amount: Decimal, quote: RateQuote) -> Decimal:
    """Amounts enter this layer as Decimal, never binary floating point."""
    if not isinstance(amount, Decimal):
        raise TypeError("amount must be Decimal")
    if not amount.is_finite() or amount <= 0:
        raise ValueError("amount must be finite and positive")
    if not quote.rate.is_finite() or quote.rate <= 0:
        raise ValueError("rate must be finite and positive")
    with localcontext() as decimal_context:
        decimal_context.prec = 64
        return (amount * quote.rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class NbpRates:
    """Historical NBP averages for ordinary transactions, not actual bank conversions.

    The caller selects the legally relevant operation date. Closing valuations,
    grant-specific rates and tax-specific valuation rules need separate policies.
    Network errors fail closed: never replace an unavailable rate with today's rate.
    """

    def __init__(self, client: httpx.Client):
        self.client = client

    def before_operation(self, currency: str, operation_date: date) -> RateQuote:
        currency = currency.upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("currency must be a three-letter code")
        if currency == "PLN":
            return RateQuote(currency, Decimal(1), operation_date, RateSource.PLN, "PLN")

        # A range covers weekends, holidays and weekly table B publication.
        # NBP rate endpoints return decimal JSON numbers: parse directly into Decimal.
        end = operation_date - timedelta(days=1)
        start = end - timedelta(days=30)
        for table in ("A", "B"):
            response = self.client.get(
                f"https://api.nbp.pl/api/exchangerates/rates/{table}/{currency}/"
                f"{start.isoformat()}/{end.isoformat()}/",
                params={"format": "json"},
                timeout=15,
            )
            if response.status_code == 404:
                continue
            response.raise_for_status()
            data = json.loads(response.text, parse_float=Decimal)
            if data.get("code") != currency or data.get("table") != table:
                raise RateUnavailable("NBP response does not match the requested currency/table")
            rates = data.get("rates", [])
            if not rates:
                continue
            row = max(rates, key=lambda item: item["effectiveDate"])
            rate_date = date.fromisoformat(row["effectiveDate"])
            rate = Decimal(row["mid"])
            if not start <= rate_date <= end or not rate.is_finite() or rate <= 0:
                raise RateUnavailable("NBP returned an invalid rate or effective date")
            return RateQuote(currency, rate, rate_date, RateSource.NBP, row["no"])
        raise RateUnavailable(
            f"No historical NBP A/B rate found for {currency} before {operation_date}"
        )
