import uuid
from datetime import date
from decimal import Decimal

from app.accounting.exchange_rates import NbpRates, RateQuote, pln_amount
from app.accounting.models import JournalLine, RateSource, Side


def valued_line(
    *,
    journal_entry_id: uuid.UUID,
    account_id: uuid.UUID,
    side: Side,
    currency: str,
    amount_currency: Decimal,
    operation_date: date,
    rates: NbpRates,
    project_id: uuid.UUID | None = None,
    actual_quote: RateQuote | None = None,
) -> JournalLine:
    """Prepare a line using a historical NBP quote or documented actual conversion.

    Actual quotes must identify bank/conversion evidence in their reference field.
    The operation date must match the parent entry; posting checks it again.
    """
    currency = currency.upper()
    if not isinstance(amount_currency, Decimal):
        raise TypeError("amount_currency must be Decimal")
    if amount_currency != amount_currency.quantize(Decimal("0.000001")):
        raise ValueError("This initial model supports original amounts with up to six decimals")
    quote = actual_quote or rates.before_operation(currency, operation_date)
    if quote.currency != currency:
        raise ValueError("Quote currency does not match the line")
    if actual_quote and (
        currency == "PLN"
        or quote.source != RateSource.ACTUAL
        or quote.date != operation_date
        or not quote.reference.strip()
    ):
        raise ValueError("Actual conversion requires same-day rate and supporting evidence")
    return JournalLine(
        journal_entry_id=journal_entry_id,
        account_id=account_id,
        side=side,
        currency=currency,
        amount_currency=amount_currency,
        exchange_rate=quote.rate,
        rate_source=quote.source,
        rate_date=quote.date,
        rate_reference=quote.reference,
        amount=pln_amount(amount_currency, quote),
        project_id=project_id,
    )
