"""PKO iPKO biznes ELIXIR-O v16: ordinary domestic PLN payments only."""

from decimal import Decimal

from app.auth.security import AuthError
from app.reimbursements.validation import iban


def nrb(value):
    account = iban(value)
    if not account.startswith("PL"):
        raise AuthError("elixir_domestic_only", 422)
    return account[2:]


def text_parts(value, count=4):
    # Fail on unsupported content rather than silently changing beneficiary details.
    if any(ord(c) < 32 or c in '"|' for c in value) or len(value) > count * 35:
        raise AuthError("elixir_invalid_text", 422)
    try:
        value.encode("iso8859-2")
    except UnicodeEncodeError as error:
        raise AuthError("elixir_invalid_text", 422) from error
    return "|".join(value[i : i + 35] for i in range(0, len(value), 35))


def party(name, address):
    return text_parts(name, 2) + "|" * (3 - (len(name) + 34) // 35) + text_parts(address, 2)


def render(items, payment_date, sender_name, sender_address):
    rows = []
    for item in items:
        source, target = nrb(item["source_account"]), nrb(item["bank_account"])
        amount = Decimal(item["amount"])
        if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal("0.01")):
            raise AuthError("invalid_money", 422)
        cents = str(int(amount * 100))
        if len(cents) > 15:
            raise AuthError("invalid_money", 422)
        fields = [
            "110",
            payment_date.strftime("%Y%m%d"),
            cents,
            source[2:10],
            "0",
            f'"{source}"',
            f'"{target}"',
            f'"{party(sender_name, sender_address)}"',
            f'"{party(item["beneficiary_name"], item["recipient_address"])}"',
            "0",
            target[2:10],
            f'"{text_parts(item["title"])}"',
            '""',
            '""',
            '"51"',
            f'"{item["reference"]}"',
        ]
        rows.append(",".join(fields))
    return ("\r\n".join(rows) + "\r\n").encode("iso8859-2")
