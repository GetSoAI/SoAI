"""SoAI - MCP catalog of exact measurement and information units [backend/mcp/tools/unit_conversion_catalog.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from fractions import Fraction
from functools import lru_cache
from types import MappingProxyType

from core.errors.exceptions import ValidationError
from mcp.tools.unit_conversion_measurements import physical_units
from mcp.tools.unit_conversion_units import (
    DATA_CATEGORY,
    DATA_RATE_CATEGORY,
    SI_POSITIVE_PREFIXES,
    TEMPERATURE_CATEGORY,
    TEMPERATURE_DIFFERENCE_CATEGORY,
    UnitDefinition,
    linear_unit,
)

__all__ = (
    "find_unit",
    "get_unit_definitions",
    "normalize_unit_name",
    "suggest_unit_symbols",
)

_IEC_PREFIXES = (
    ("Ki", "kibi"),
    ("Mi", "mebi"),
    ("Gi", "gibi"),
    ("Ti", "tebi"),
    ("Pi", "pebi"),
    ("Ei", "exbi"),
    ("Zi", "zebi"),
    ("Yi", "yobi"),
    ("Ri", "robi"),
    ("Qi", "quebi"),
)


def _temperature_units() -> tuple[UnitDefinition, ...]:
    fahrenheit_scale = Fraction(5, 9)
    return (
        UnitDefinition(
            "°C",
            TEMPERATURE_CATEGORY,
            Fraction(1),
            ("celsius", "degree celsius", "degrees celsius"),
            ("C", "c", "°c", "℃"),
            Fraction("273.15"),
        ),
        UnitDefinition(
            "°F",
            TEMPERATURE_CATEGORY,
            fahrenheit_scale,
            ("fahrenheit", "degree fahrenheit", "degrees fahrenheit"),
            ("F", "f", "°f", "℉"),
            Fraction("459.67"),
        ),
        UnitDefinition("K", TEMPERATURE_CATEGORY, Fraction(1), ("kelvin", "kelvins"), ("k", "K")),
        UnitDefinition(
            "°R",
            TEMPERATURE_CATEGORY,
            fahrenheit_scale,
            ("rankine", "degree rankine", "degrees rankine"),
            ("R", "r", "°r"),
        ),
        linear_unit(
            "Δ°C",
            TEMPERATURE_DIFFERENCE_CATEGORY,
            1,
            "celsius difference",
            "delta celsius",
            symbols=("ΔC", "delta_degC"),
        ),
        linear_unit(
            "Δ°F",
            TEMPERATURE_DIFFERENCE_CATEGORY,
            fahrenheit_scale,
            "fahrenheit difference",
            "delta fahrenheit",
            symbols=("ΔF", "delta_degF"),
        ),
        linear_unit(
            "ΔK",
            TEMPERATURE_DIFFERENCE_CATEGORY,
            1,
            "kelvin difference",
            "delta kelvin",
            symbols=("delta_K",),
        ),
        linear_unit(
            "Δ°R",
            TEMPERATURE_DIFFERENCE_CATEGORY,
            fahrenheit_scale,
            "rankine difference",
            "delta rankine",
            symbols=("ΔR", "delta_degR"),
        ),
    )


def _data_units() -> tuple[UnitDefinition, ...]:
    prefixes = (
        ("", "", 1),
        *(
            (symbol, name, 10**exponent)
            for symbol, name, exponent in SI_POSITIVE_PREFIXES
            if exponent >= 3
        ),
        *(
            (symbol, name, 1024**exponent)
            for exponent, (symbol, name) in enumerate(_IEC_PREFIXES, 1)
        ),
    )
    sizes = tuple(
        unit
        for symbol, name, factor in prefixes
        for unit in (
            linear_unit(
                f"{symbol}B",
                DATA_CATEGORY,
                factor,
                f"{name}byte",
                f"{name}bytes",
            ),
            linear_unit(
                f"{symbol}bit",
                DATA_CATEGORY,
                Fraction(factor, 8),
                f"{name}bit",
                f"{name}bits",
                symbols=(f"{symbol}b",),
            ),
        )
    )
    return (
        *sizes,
        *(
            linear_unit(
                f"{unit.symbol}/{time_symbol}",
                DATA_RATE_CATEGORY,
                unit.factor / seconds,
                *(f"{name} per {time_name}" for name in unit.names),
                symbols=(
                    *(f"{symbol}/{time_symbol}" for symbol in unit.symbols),
                    *(
                        tuple(f"{symbol}ps" for symbol in (unit.symbol, *unit.symbols))
                        if time_symbol == "s"
                        else ()
                    ),
                ),
            )
            for time_symbol, time_name, seconds in (
                ("s", "second", 1),
                ("min", "minute", 60),
                ("h", "hour", 3600),
            )
            for unit in sizes
        ),
    )


@lru_cache(maxsize=1)
def get_unit_definitions() -> tuple[UnitDefinition, ...]:
    return (*_temperature_units(), *physical_units(), *_data_units())


@lru_cache(maxsize=1)
def _build_unit_indexes() -> (
    tuple[MappingProxyType[str, UnitDefinition], MappingProxyType[str, UnitDefinition]]
):
    symbols: dict[str, UnitDefinition] = {}
    names: dict[str, UnitDefinition] = {}
    for unit in get_unit_definitions():
        for symbol in (unit.symbol, *unit.symbols):
            if symbol in symbols:
                raise ValidationError(f"Conflicting conversion unit symbol: {symbol}")
            symbols[symbol] = unit
        for name in unit.names:
            if name in names:
                raise ValidationError(f"Conflicting conversion unit name: {name}")
            names[name] = unit
    for symbol, unit in symbols.items():
        named_unit = names.get(symbol.casefold())
        if named_unit is not None and named_unit != unit:
            raise ValidationError(f"Conversion unit name conflicts with symbol: {symbol}")
    return MappingProxyType(symbols), MappingProxyType(names)


_REGIONAL_QUALIFIERS = ("US", "UK", "Imperial", "imp", "AU")
_QUALIFIED_UNIT_PREFIXES = (
    "us ",
    "us liquid ",
    "us dry ",
    "us legal ",
    "us nutrition labeling ",
    "imp ",
    "imperial ",
    "uk ",
    "metric ",
    "au ",
    "australian ",
    "oil ",
    "petroleum ",
    "short ",
    "long ",
)


def normalize_unit_name(name: str) -> str:
    normalized = "/".join(" ".join(part.split()) for part in name.split("/"))
    qualifier, space, unit = normalized.partition(" ")
    if space:
        for region in _REGIONAL_QUALIFIERS:
            if qualifier.casefold() == region.casefold():
                return f"{region} {unit}"
    return normalized


def find_unit(name: str) -> UnitDefinition | None:
    symbols, names = _build_unit_indexes()
    return symbols.get(name) or names.get(name.casefold())


def suggest_unit_symbols(name: str, category: str | None) -> tuple[str, ...]:
    normalized = name.casefold()
    return tuple(
        unit.symbol
        for unit in get_unit_definitions()
        if (category is None or unit.category == category)
        and any(
            normalized == alias.casefold()
            or any(alias.casefold() == prefix + normalized for prefix in _QUALIFIED_UNIT_PREFIXES)
            for alias in (unit.symbol, *unit.symbols, *unit.names)
        )
    )
