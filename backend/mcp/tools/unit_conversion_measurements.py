"""SoAI - Exact physical measurement units for MCP conversions [backend/mcp/tools/unit_conversion_measurements.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from fractions import Fraction

from mcp.tools.unit_conversion_units import (
    AREA_CATEGORY,
    LENGTH_CATEGORY,
    SI_NEGATIVE_PREFIXES,
    SI_POSITIVE_PREFIXES,
    SPEED_CATEGORY,
    TIME_CATEGORY,
    VOLUME_CATEGORY,
    WEIGHT_CATEGORY,
    UnitDefinition,
    linear_unit,
)

__all__ = ("physical_units",)

_NAUTICAL_MILE = 1852
_HOUR = 3600


def _metric_units(
    category: str,
    symbol: str,
    factor: Fraction,
    names: tuple[str, ...],
    *,
    alternate_symbol: str = "",
) -> tuple[UnitDefinition, ...]:
    return tuple(
        linear_unit(
            prefix_symbol + symbol,
            category,
            factor * Fraction(10) ** exponent,
            *(prefix_name + name for name in names),
            symbols=tuple(
                marker + base
                for base in (symbol, alternate_symbol)
                for marker in (("µ", "μ", "u") if prefix_symbol == "µ" else (prefix_symbol,))
                if base and (marker != prefix_symbol or base != symbol)
            ),
        )
        for prefix_symbol, prefix_name, exponent in (
            ("", "", 0),
            *SI_POSITIVE_PREFIXES,
            *SI_NEGATIVE_PREFIXES,
        )
    )


def _weight_units() -> tuple[UnitDefinition, ...]:
    pound = Fraction("0.45359237")
    grain = pound / 7000
    troy_ounce = 480 * grain
    return (
        *_metric_units(WEIGHT_CATEGORY, "g", Fraction(1, 1000), ("gram", "grams")),
        linear_unit("lb", WEIGHT_CATEGORY, pound, "pound", "pounds", "lbs"),
        linear_unit(
            "oz",
            WEIGHT_CATEGORY,
            pound / 16,
            "ounce",
            "ounces",
            "avoirdupois ounce",
            "avoirdupois ounces",
        ),
        linear_unit("gr", WEIGHT_CATEGORY, grain, "grain", "grains"),
        linear_unit(
            "ct",
            WEIGHT_CATEGORY,
            Fraction(1, 5000),
            "metric carat",
            "metric carats",
            "carat",
            "carats",
        ),
        linear_unit("dwt", WEIGHT_CATEGORY, 24 * grain, "pennyweight", "pennyweights"),
        linear_unit("lb t", WEIGHT_CATEGORY, 12 * troy_ounce, "troy pound", "troy pounds"),
        linear_unit(
            "oz t",
            WEIGHT_CATEGORY,
            troy_ounce,
            "troy ounce",
            "troy ounces",
            symbols=("ozt",),
        ),
        linear_unit(
            "t",
            WEIGHT_CATEGORY,
            1000,
            "tonne",
            "tonnes",
            "metric ton",
            "metric tons",
        ),
        linear_unit("st", WEIGHT_CATEGORY, 14 * pound, "stone", "stones"),
        linear_unit(
            "short_ton",
            WEIGHT_CATEGORY,
            2000 * pound,
            "short ton",
            "short tons",
            "us ton",
            "us tons",
        ),
        linear_unit(
            "long_ton",
            WEIGHT_CATEGORY,
            2240 * pound,
            "long ton",
            "long tons",
            "imperial ton",
            "imperial tons",
        ),
    )


def _powered_units(
    lengths: tuple[UnitDefinition, ...],
    category: str,
    power: int,
) -> tuple[UnitDefinition, ...]:
    prefix, suffix = ("square", "²") if power == 2 else ("cubic", "³")
    return tuple(
        linear_unit(
            f"{unit.symbol}{suffix}",
            category,
            unit.factor**power,
            *(f"{prefix} {name}" for name in unit.names),
            symbols=(
                *(f"{unit.symbol}{notation}" for notation in (f"^{power}", str(power))),
                *(
                    f"{alias}{notation}"
                    for alias in unit.symbols
                    for notation in (suffix, f"^{power}", str(power))
                ),
            ),
        )
        for unit in lengths
    )


def _volume_units(
    lengths: tuple[UnitDefinition, ...], inch: Fraction, foot: Fraction
) -> tuple[UnitDefinition, ...]:
    litre = Fraction(1, 1000)
    us_gallon = 231 * inch**3
    imperial_gallon = Fraction("4.54609") * litre
    dry_bushel = Fraction("2150.42") * inch**3
    regional_measures = (
        ("gal", "gallon", 1, 1),
        ("qt", "quart", 4, 4),
        ("pt", "pint", 8, 8),
        ("fl oz", "fluid ounce", 128, 160),
    )
    return (
        *_powered_units(lengths, VOLUME_CATEGORY, 3),
        *_metric_units(
            VOLUME_CATEGORY,
            "L",
            litre,
            ("litre", "litres", "liter", "liters"),
            alternate_symbol="l",
        ),
        linear_unit(
            "acre-ft",
            VOLUME_CATEGORY,
            43560 * foot**3,
            "acre-foot",
            "acre-feet",
        ),
        linear_unit(
            "oil bbl",
            VOLUME_CATEGORY,
            42 * us_gallon,
            "petroleum barrel",
            "petroleum barrels",
            "oil barrel",
            "oil barrels",
        ),
        *(
            linear_unit(
                f"US dry {symbol}",
                VOLUME_CATEGORY,
                dry_bushel / divisor,
                f"us dry {name}",
                f"us dry {name}s",
            )
            for symbol, name, divisor in (
                ("bushel", "bushel", 1),
                ("qt", "quart", 32),
                ("pt", "pint", 64),
            )
        ),
        *(
            linear_unit(
                symbol, VOLUME_CATEGORY, Fraction(millilitres, 10**6), name, f"{name}s", *aliases
            )
            for symbol, millilitres, name, aliases in (
                ("US legal cup", 240, "us legal cup", ("us nutrition labeling cup",)),
                ("US legal tbsp", 15, "us legal tablespoon", ()),
                ("US legal tsp", 5, "us legal teaspoon", ()),
                ("US legal fl oz", 30, "us legal fluid ounce", ()),
                ("metric cup", 250, "metric cup", ()),
                ("metric tbsp", 15, "metric tablespoon", ()),
                ("metric tsp", 5, "metric teaspoon", ()),
                ("AU tbsp", 20, "australian tablespoon", ()),
            )
        ),
        *(
            linear_unit(
                f"US {symbol}",
                VOLUME_CATEGORY,
                us_gallon / divisor,
                f"us {name}",
                f"us {name}s",
                f"us liquid {name}",
                f"us liquid {name}s",
                symbols=(
                    f"US liquid {symbol}",
                    *(("US fl. oz.",) if symbol == "fl oz" else ()),
                ),
            )
            for symbol, name, divisor, _imperial_divisor in (
                *regional_measures,
                ("cup", "cup", 16, 0),
                ("tbsp", "tablespoon", 256, 0),
                ("tsp", "teaspoon", 768, 0),
            )
        ),
        *(
            linear_unit(
                f"imp {symbol}",
                VOLUME_CATEGORY,
                imperial_gallon / divisor,
                f"imperial {name}",
                f"imperial {name}s",
                f"uk {name}",
                f"uk {name}s",
                symbols=(
                    f"Imperial {symbol}",
                    f"UK {symbol}",
                    *(
                        ("imp fl. oz.", "Imperial fl. oz.", "UK fl. oz.")
                        if symbol == "fl oz"
                        else ()
                    ),
                ),
            )
            for symbol, name, _us_divisor, divisor in regional_measures
        ),
    )


def _time_and_speed_units(
    lengths: tuple[UnitDefinition, ...], mile: Fraction
) -> tuple[UnitDefinition, ...]:
    return (
        *(
            (
                linear_unit(unit.symbol, unit.category, unit.factor, *unit.names, "sec", "secs")
                if unit.symbol == "s"
                else unit
            )
            for unit in _metric_units(TIME_CATEGORY, "s", Fraction(1), ("second", "seconds"))
        ),
        linear_unit("min", TIME_CATEGORY, 60, "minute", "minutes", "mins"),
        linear_unit("h", TIME_CATEGORY, _HOUR, "hour", "hours", "hr", "hrs"),
        linear_unit("d", TIME_CATEGORY, 24 * _HOUR, "day", "days"),
        linear_unit("wk", TIME_CATEGORY, 7 * 24 * _HOUR, "week", "weeks", "wks"),
        linear_unit(
            "km/h",
            SPEED_CATEGORY,
            Fraction(1000, _HOUR),
            "kilometer per hour",
            "kilometers per hour",
            "kilometre per hour",
            "kilometres per hour",
            symbols=("kph", "km/hr"),
        ),
        linear_unit(
            "mph",
            SPEED_CATEGORY,
            mile / _HOUR,
            "mile per hour",
            "miles per hour",
            symbols=("mi/h",),
        ),
        *(
            linear_unit(
                f"{unit.symbol}/{time_symbol}",
                SPEED_CATEGORY,
                unit.factor / seconds,
                *(f"{name} per {time_name}" for name in unit.names),
            )
            for time_symbol, time_name, seconds, length_symbols in (
                ("s", "second", 1, ("mm", "cm", "m", "km", "ft")),
                ("min", "minute", 60, ("m", "ft")),
                ("h", "hour", _HOUR, ("m",)),
            )
            for unit in lengths
            if unit.symbol in length_symbols
        ),
        linear_unit(
            "kt", SPEED_CATEGORY, Fraction(_NAUTICAL_MILE, _HOUR), "knot", "knots", symbols=("kn",)
        ),
    )


def physical_units() -> tuple[UnitDefinition, ...]:
    inch = Fraction("0.0254")
    foot = 12 * inch
    yard = 3 * foot
    mile = 1760 * yard
    lengths = (
        *_metric_units(LENGTH_CATEGORY, "m", Fraction(1), ("meter", "meters", "metre", "metres")),
        linear_unit("mi", LENGTH_CATEGORY, mile, "mile", "miles"),
        linear_unit("yd", LENGTH_CATEGORY, yard, "yard", "yards"),
        linear_unit("ft", LENGTH_CATEGORY, foot, "foot", "feet"),
        linear_unit("in", LENGTH_CATEGORY, inch, "inch", "inches"),
        linear_unit("nmi", LENGTH_CATEGORY, _NAUTICAL_MILE, "nautical mile", "nautical miles"),
    )
    return (
        *lengths,
        *_weight_units(),
        linear_unit(
            "Å",
            LENGTH_CATEGORY,
            Fraction(1, 10**10),
            "ångström",
            "ångströms",
            "angstrom",
            "angstroms",
        ),
        linear_unit("mil", LENGTH_CATEGORY, inch / 1000, "mil", "mils", "thou"),
        linear_unit("fathom", LENGTH_CATEGORY, 6 * foot, "fathom", "fathoms"),
        linear_unit("fur", LENGTH_CATEGORY, 660 * foot, "furlong", "furlongs"),
        *_powered_units(lengths, AREA_CATEGORY, 2),
        linear_unit("a", AREA_CATEGORY, 100, "are", "ares"),
        linear_unit("ha", AREA_CATEGORY, 10000, "hectare", "hectares"),
        linear_unit("acre", AREA_CATEGORY, 4840 * yard**2, "acre", "acres", symbols=("ac",)),
        *_volume_units(lengths, inch, foot),
        *_time_and_speed_units(lengths, mile),
    )
