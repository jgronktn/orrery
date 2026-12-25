"""Amounts with units: "300 mm", "100 ft", "2 mL", or plain pieces. Exact fractions, so
ten boards with 10% spares is eleven, not twelve."""
from __future__ import annotations

import math
import re
from fractions import Fraction

# Name → (what it measures, how many of the base unit it is).
_UNITS: dict[str, tuple[str, Fraction]] = {
    "mm": ("length", Fraction(1)), "cm": ("length", Fraction(10)), "m": ("length", Fraction(1000)),
    "in": ("length", Fraction("25.4")), "ft": ("length", Fraction("304.8")),
    "mL": ("volume", Fraction(1)), "L": ("volume", Fraction(1000)),
    "g": ("weight", Fraction(1)), "kg": ("weight", Fraction(1000)),
    "oz": ("weight", Fraction("28.349523125")), "lb": ("weight", Fraction("453.59237")),
}
_ALSO = {
    "millimeter": "mm", "centimeter": "cm", "meter": "m", "metre": "m", "inch": "in", "inche": "in", '"': "in",
    "foot": "ft", "feet": "ft", "'": "ft", "milliliter": "mL", "millilitre": "mL", "liter": "L", "litre": "L",
    "gram": "g", "kilogram": "kg", "ounce": "oz", "pound": "lb", "lbs": "lb",
    "ea": "", "each": "", "pc": "", "pcs": "", "piece": "", "unit": "",
}
_AMOUNT = re.compile(r"\$?\s*(\d[\d,]*(?:\.\d+)?|\.\d+)\s*([A-Za-z]+|[\"'])?\.?")


def unit_name(text: str) -> str | None:
    """The unit as we write it, "" for pieces, or None if it isn't one we know."""
    t = text.strip().rstrip(".").lower()
    if not t:
        return ""
    by_lower = {u.lower(): u for u in _UNITS}
    for name in (t, t.removesuffix("s")):
        if name in by_lower:
            return by_lower[name]
        if name in _ALSO:
            return _ALSO[name]
    return None


def parse(text: str) -> tuple[Fraction, str] | None:
    """"100 ft" → (100, "ft"); "40" and "40 pcs" → (40, "")."""
    m = _AMOUNT.fullmatch((text or "").strip())
    if not m or (unit := unit_name(m[2] or "")) is None:
        return None
    return Fraction(m[1].replace(",", "")), unit


def amount(qty: str, unit: str) -> tuple[Fraction, str] | None:
    """A register's separate quantity and unit cells as one amount."""
    return parse(f"{qty} {unit}")


def convert(value: Fraction, unit: str, to: str) -> Fraction | None:
    """None if one doesn't measure what the other does (feet of something sold by weight)."""
    if unit == to:
        return value
    a, b = _UNITS.get(unit), _UNITS.get(to)
    return value * a[1] / b[1] if a and b and a[0] == b[0] else None


def up(value: Fraction, unit: str) -> Fraction:
    """Whole pieces; measured amounts to the next hundredth."""
    return Fraction(math.ceil(value)) if not unit else Fraction(math.ceil(value * 100), 100)


def show(value: Fraction | None, unit: str = "", places: int = 4) -> str:
    if value is None:
        return ""
    text = f"{float(value):.{places}f}".rstrip("0").rstrip(".") if value.denominator != 1 else str(value.numerator)
    return f"{text} {unit}".strip()


def money(value: Fraction | None) -> str:
    return "" if value is None else f"${float(value):,.2f}"
