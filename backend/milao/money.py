"""Money is always a whole number of paisa. Floats never touch it."""

from decimal import Decimal, InvalidOperation

_BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def ascii_digits(text: str) -> str:
    """Bangla digits to ASCII, so a file typed as ১২৫০ still imports."""
    return text.translate(_BANGLA_DIGITS)


def parse_taka(text: str) -> int:
    """'1,250.50' -> 125050. Rejects anything finer than one paisa."""
    cleaned = ascii_digits(text).replace(",", "").replace("৳", "").strip()
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f"{text!r} is not an amount") from None
    if not value.is_finite():
        raise ValueError(f"{text!r} is not an amount")
    paisa = value * 100
    if paisa != paisa.to_integral_value():
        raise ValueError(f"{text!r} has more than two decimal places")
    if abs(paisa) > 10**14:
        raise ValueError(f"{text!r} is too large")
    return int(paisa)


def format_taka(paisa: int) -> str:
    """125050 -> '1,250.50', grouped the South Asian way (1,00,000)."""
    sign = "-" if paisa < 0 else ""
    whole, rest = divmod(abs(paisa), 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return f"{sign}{','.join([*groups, tail])}.{rest:02d}"


def fee_for(gross: int, bps: int) -> int:
    """Fee in paisa at `bps` hundredths of a percent, rounded half up."""
    sign = -1 if gross < 0 else 1
    return sign * ((abs(gross) * bps + 5000) // 10000)
