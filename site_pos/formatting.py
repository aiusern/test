"""Small helpers for showing and parsing numbers."""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal


def to_money(value) -> float:
    """Round to 2 decimals, half-up (like a till), never returning -0.0."""
    d = Decimal(str(float(value or 0))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(d) + 0.0


def to_qty(value) -> float:
    """Quantities may be fractional (e.g. 2.5 m³ of sand); keep 3 decimals."""
    d = Decimal(str(float(value or 0))).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    return float(d) + 0.0


def fmt_money(value, currency: str = "$") -> str:
    value = to_money(value)
    sign = "-" if value < 0 else ""
    return f"{sign}{currency}{abs(value):,.2f}"


def fmt_qty(value) -> str:
    value = to_qty(value)
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.3f}".rstrip("0").rstrip(".")


def parse_number(text, *, allow_empty: bool = False, default: float = 0.0) -> float:
    """Parse user input such as ' 1,250.50 ' into a float. Raises ValueError."""
    s = str(text if text is not None else "").strip()
    if not s:
        if allow_empty:
            return default
        raise ValueError("Please enter a number.")
    s = s.replace(",", "").replace(" ", "")
    s = re.sub(r"^[^\d\-.]+", "", s)  # tolerate a leading currency symbol
    try:
        return float(s)
    except ValueError:
        raise ValueError(f"“{text}” is not a valid number.") from None
