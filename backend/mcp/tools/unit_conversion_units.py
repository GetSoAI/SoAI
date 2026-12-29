"""SoAI - Unit conversion dimensions, SI prefixes, and exact definitions [backend/mcp/tools/unit_conversion_units.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

__all__ = (
    "AREA_CATEGORY",
    "DATA_CATEGORY",
    "DATA_RATE_CATEGORY",
    "LENGTH_CATEGORY",
    "MAX_UNIT_LENGTH",
    "SI_NEGATIVE_PREFIXES",
    "SI_POSITIVE_PREFIXES",
    "SPEED_CATEGORY",
    "TEMPERATURE_CATEGORY",
    "TEMPERATURE_DIFFERENCE_CATEGORY",
    "TIME_CATEGORY",
    "UNIT_CATEGORIES",
    "VOLUME_CATEGORY",
    "WEIGHT_CATEGORY",
    "UnitDefinition",
    "linear_unit",
)

MAX_UNIT_LENGTH = 128

TEMPERATURE_CATEGORY = "temperature"
TEMPERATURE_DIFFERENCE_CATEGORY = "temperature_difference"
LENGTH_CATEGORY = "length"
WEIGHT_CATEGORY = "weight"
DATA_CATEGORY = "data"
DATA_RATE_CATEGORY = "data_rate"
AREA_CATEGORY = "area"
VOLUME_CATEGORY = "volume"
TIME_CATEGORY = "time"
SPEED_CATEGORY = "speed"
UNIT_CATEGORIES = (
    TEMPERATURE_CATEGORY,
    TEMPERATURE_DIFFERENCE_CATEGORY,
    LENGTH_CATEGORY,
    WEIGHT_CATEGORY,
    DATA_CATEGORY,
    DATA_RATE_CATEGORY,
    AREA_CATEGORY,
    VOLUME_CATEGORY,
    TIME_CATEGORY,
    SPEED_CATEGORY,
)

SI_POSITIVE_PREFIXES = (
    ("da", "deca", 1),
    ("h", "hecto", 2),
    ("k", "kilo", 3),
    ("M", "mega", 6),
    ("G", "giga", 9),
    ("T", "tera", 12),
    ("P", "peta", 15),
    ("E", "exa", 18),
    ("Z", "zetta", 21),
    ("Y", "yotta", 24),
    ("R", "ronna", 27),
    ("Q", "quetta", 30),
)
SI_NEGATIVE_PREFIXES = (
    ("d", "deci", -1),
    ("c", "centi", -2),
    ("m", "milli", -3),
    ("µ", "micro", -6),
    ("n", "nano", -9),
    ("p", "pico", -12),
    ("f", "femto", -15),
    ("a", "atto", -18),
    ("z", "zepto", -21),
    ("y", "yocto", -24),
    ("r", "ronto", -27),
    ("q", "quecto", -30),
)


@dataclass(frozen=True, slots=True)
class UnitDefinition:
    symbol: str
    category: str
    factor: Fraction
    names: tuple[str, ...]
    symbols: tuple[str, ...] = ()
    offset: Fraction = Fraction(0)


def linear_unit(
    symbol: str,
    category: str,
    factor: Fraction | int,
    *names: str,
    symbols: tuple[str, ...] = (),
) -> UnitDefinition:
    return UnitDefinition(symbol, category, Fraction(factor), names, symbols)
