import uuid
from datetime import date
from decimal import Decimal

import httpx
import pytest

from app.accounting.exchange_rates import NbpRates, RateQuote, RateUnavailable, pln_amount
from app.accounting.lines import valued_line
from app.accounting.models import RateSource, Side


def test_historical_rate_uses_previous_publication_and_decimal():
    def handle(request):
        # Monday operation: last applicable table was published on Friday.
        assert request.url.path.endswith("/2026-11-06/2026-12-06/")
        return httpx.Response(
            200,
            text='{"table":"A","code":"EUR","rates":['
            '{"no":"235/A/NBP/2026","effectiveDate":"2026-12-04",'
            '"mid":4.2345}]}',
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        quote = NbpRates(client).before_operation("eur", date(2026, 12, 7))
    assert quote.rate == Decimal("4.2345")
    assert quote.date == date(2026, 12, 4)
    assert quote.reference == "235/A/NBP/2026"


def test_table_b_fallback():
    def handle(request):
        if "/A/" in request.url.path:
            return httpx.Response(404)
        return httpx.Response(
            200,
            text='{"table":"B","code":"BHD","rates":['
            '{"no":"048/B/NBP/2026","effectiveDate":"2026-12-02",'
            '"mid":10.1234}]}',
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        quote = NbpRates(client).before_operation("BHD", date(2026, 12, 7))
    assert quote.rate == Decimal("10.1234")


def test_pln_needs_no_network():
    def handle(request):
        raise AssertionError("PLN must not contact NBP")

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        quote = NbpRates(client).before_operation("PLN", date(2026, 12, 7))
    assert quote.rate == Decimal(1)
    assert quote.source == RateSource.PLN


def test_missing_rate_fails_closed():
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))) as client:
        with pytest.raises(RateUnavailable):
            NbpRates(client).before_operation("ZZZ", date(2026, 12, 7))


def test_network_failure_is_not_treated_as_missing_rate():
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as client:
        with pytest.raises(httpx.HTTPStatusError):
            NbpRates(client).before_operation("EUR", date(2026, 12, 7))


def test_rate_on_operation_date_is_not_accepted():
    def handle(request):
        return httpx.Response(
            200,
            text='{"table":"A","code":"EUR","rates":['
            '{"no":"x","effectiveDate":"2026-12-07","mid":4.2}]}',
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(RateUnavailable):
            NbpRates(client).before_operation("EUR", date(2026, 12, 7))


def test_decimal_rounding_and_actual_conversion():
    quote = RateQuote("EUR", Decimal("4.2345"), date(2026, 12, 7), RateSource.ACTUAL, "Bank FX/1")
    assert pln_amount(Decimal("10.00"), quote) == Decimal("42.35")
    with pytest.raises(TypeError):
        pln_amount(10.0, quote)
    with httpx.Client() as client:
        line = valued_line(
            journal_entry_id=uuid.uuid4(),
            account_id=uuid.uuid4(),
            side=Side.DEBIT,
            currency="EUR",
            amount_currency=Decimal("10"),
            operation_date=quote.date,
            rates=NbpRates(client),
            actual_quote=quote,
        )
    assert line.amount == Decimal("42.35") and line.rate_source == RateSource.ACTUAL


def test_three_decimal_currency_amount_is_preserved():
    quote = RateQuote("BHD", Decimal("10"), date(2026, 12, 7), RateSource.ACTUAL, "Bank FX/2")
    with httpx.Client() as client:
        line = valued_line(
            journal_entry_id=uuid.uuid4(),
            account_id=uuid.uuid4(),
            side=Side.DEBIT,
            currency="BHD",
            amount_currency=Decimal("1.234"),
            operation_date=quote.date,
            rates=NbpRates(client),
            actual_quote=quote,
        )
    assert line.amount_currency == Decimal("1.234")
    assert line.amount == Decimal("12.34")
