"""SoAI - Exact power admission and bounded symbolic scaling [backend/core/math/symbolic_power_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math

from sympy import (
    Add,
    Basic,
    Eq,
    Expr,
    Float,
    Gt,
    I,
    Integer,
    Mul,
    Piecewise,
    Pow,
    Rational,
    exp,
    log,
    nan,
    true,
)

from core.math.errors import MathExpressionError
from core.math.exact_integers import exact_integer_power
from core.math.expression_limits import MAX_PROGRAM_NODES
from core.math.symbolic_complex_expansion import rectangular_numeric_components
from core.math.symbolic_precision import evaluate_symbolic_float
from core.math.symbolic_values import (
    float_precision_bits,
    require_expression,
)

__all__ = (
    "symbolic_power",
    "ensure_symbolic_power_within_budget",
    "prepare_symbolic_transformation_node",
)


def ensure_symbolic_power_within_budget(base: Basic, exponent: Basic) -> None:
    if not isinstance(exponent, Rational):
        return
    if isinstance(base, Rational):
        magnitude = abs(int(exponent.p)) // int(exponent.q)
        exact_integer_power(int(base.p), magnitude)
        exact_integer_power(int(base.q), magnitude)
    elif isinstance(base, Mul):
        for factor in base.args:
            ensure_symbolic_power_within_budget(factor, exponent)
    elif isinstance(base, Pow) and isinstance(base.exp, Rational):
        ensure_symbolic_power_within_budget(base.base, base.exp * exponent)


def prepare_symbolic_transformation_node(
    value: Basic, *, collect_exponent_factors: bool = False
) -> Basic:
    if not isinstance(value, Expr):
        return value
    powers: dict[Expr, Expr] = {}
    exact_powers: dict[Expr, Expr] = {}
    untouched: list[Expr] = []
    needs_collection = False
    for factor in value.args if isinstance(value, Mul) else (value,):
        collected: dict[Expr, Expr] = {}
        if isinstance(factor, Float):
            arguments, _options = factor.__getnewargs_ex__()
            sign, hexadecimal, binary_exponent, _bits = arguments[0]
            untouched.append(
                Float((sign, int(hexadecimal, 16), 0), precision=float_precision_bits(factor))
            )
            powers[Integer(2)] = powers.get(Integer(2), Integer(0)) + binary_exponent
            continue
        if isinstance(factor, Rational) and factor != 0:
            powers[abs(factor)] = powers.get(abs(factor), Integer(0)) + 1
            if factor < 0:
                untouched.append(Integer(-1))
            continue
        if (
            isinstance(factor, Pow)
            and isinstance(factor.base, Rational)
            and factor.base > 0
            and not factor.exp.has(Float)
        ):
            collected[factor.base] = factor.exp
        elif not isinstance(factor, exp) or not _collect_exponential_powers(
            require_expression(factor.args[0], position=1), Integer(1), collected
        ):
            untouched.append(require_expression(factor, position=1))
            continue
        for base, exponent in collected.items():
            powers[base] = powers.get(base, Integer(0)) + exponent
            exact_powers[base] = exact_powers.get(base, Integer(0)) + exponent
            try:
                _ensure_expanded_power_within_budget(
                    base, exponent, collect_exponent_factors=collect_exponent_factors
                )
            except MathExpressionError:
                needs_collection = True
    if not needs_collection:
        for base, exponent in exact_powers.items():
            try:
                _ensure_expanded_power_within_budget(
                    base, exponent, collect_exponent_factors=collect_exponent_factors
                )
            except MathExpressionError:
                needs_collection = True
                break
    if not needs_collection:
        return value
    if not isinstance(value, Mul):
        for base, exponent in powers.items():
            _ensure_expanded_power_within_budget(
                base, exponent, collect_exponent_factors=collect_exponent_factors
            )
        return value
    reduced = _coprime_positive_powers(powers)
    untouched, reduced = _scale_approximate_factors(untouched, reduced)
    for integer_base, exponent in reduced.items():
        _ensure_expanded_power_within_budget(
            Integer(integer_base), exponent, collect_exponent_factors=collect_exponent_factors
        )
    return Mul(
        *untouched,
        *(Pow(Integer(base), exponent, evaluate=False) for base, exponent in reduced.items()),
        evaluate=False,
    )


def _scale_approximate_factors(
    untouched: list[Expr], powers: dict[int, Expr]
) -> tuple[list[Expr], dict[int, Expr]]:
    approximate = [
        factor
        for factor in untouched
        if factor.has(Float) and rectangular_numeric_components(factor) is not None
    ]
    if not approximate:
        return untouched, powers
    constants: dict[int, Expr] = {}
    remaining: dict[int, Expr] = {}
    for base, exponent in powers.items():
        terms = exponent.args if isinstance(exponent, Add) else (exponent,)
        constant = Add(*(term for term in terms if isinstance(term, Rational)))
        residual = exponent - constant
        if constant != 0:
            constants[base] = constant
        if residual != 0:
            remaining[base] = residual
    components = rectangular_numeric_components(Mul(*approximate))
    if components is None:
        raise MathExpressionError("Numerical power scaling needs concrete numeric components")
    real, imaginary = components
    return [
        *(factor for factor in untouched if factor not in approximate),
        _scale_component(real, constants) + I * _scale_component(imaginary, constants),
    ], remaining


def _scale_component(value: Expr, powers: dict[int, Expr]) -> Expr:
    if value == 0:
        return value
    if isinstance(value, Rational):
        combined: dict[Expr, Expr] = {Integer(base): exponent for base, exponent in powers.items()}
        combined[abs(value)] = combined.get(abs(value), Integer(0)) + 1
        reduced = _coprime_positive_powers(combined)
        for base, exponent in reduced.items():
            ensure_symbolic_power_within_budget(Integer(base), exponent)
        return Mul(
            Integer(-1 if value < 0 else 1),
            *(Pow(Integer(base), exponent) for base, exponent in reduced.items()),
        )
    if not isinstance(value, Float):
        raise MathExpressionError("Numerical power scaling needs concrete numeric components")
    precision = float_precision_bits(value)
    evaluated = evaluate_symbolic_float(
        Mul(
            value,
            *(Pow(Integer(base), exponent, evaluate=False) for base, exponent in powers.items()),
            evaluate=False,
        ),
        precision,
    )
    if not isinstance(evaluated, Float | Rational):
        raise MathExpressionError("Numerical power scaling could not be evaluated")
    return Float(evaluated, precision=precision)


def _ensure_expanded_power_within_budget(
    base: Expr, exponent: Expr, *, collect_exponent_factors: bool
) -> None:
    ensure_symbolic_power_within_budget(base, exponent)
    if isinstance(exponent, Add):
        for term in exponent.args:
            if isinstance(term, Rational):
                ensure_symbolic_power_within_budget(base, term)
    if collect_exponent_factors and isinstance(exponent, Mul):
        for factor in exponent.args:
            if isinstance(factor, Rational):
                ensure_symbolic_power_within_budget(base, factor)


def _coprime_positive_powers(powers: dict[Expr, Expr]) -> dict[int, Expr]:
    reduced: dict[int, Expr] = {}
    for base, exponent in powers.items():
        if isinstance(base, Rational):
            _add_positive_power(reduced, int(base.p), exponent)
            _add_positive_power(reduced, int(base.q), -exponent)
    remaining = MAX_PROGRAM_NODES**2
    for _step in range(MAX_PROGRAM_NODES):
        entries = tuple(reduced.items())
        for index, (first, first_exponent) in enumerate(entries):
            for second, second_exponent in entries[index + 1 :]:
                remaining -= 1
                if remaining < 0:
                    raise MathExpressionError("Rational power collection is too complex")
                common = math.gcd(first, second)
                if common == 1:
                    continue
                del reduced[first], reduced[second]
                first_rest, first_count = _remove_integer_power(first, common)
                second_rest, second_count = _remove_integer_power(second, common)
                _add_positive_power(reduced, first_rest, first_exponent)
                _add_positive_power(reduced, second_rest, second_exponent)
                _add_positive_power(
                    reduced, common, first_exponent * first_count + second_exponent * second_count
                )
                break
            else:
                continue
            break
        else:
            return reduced
    raise MathExpressionError("Rational power collection is too complex")


def _remove_integer_power(value: int, factor: int) -> tuple[int, int]:
    powers = [(factor, 1)]
    while powers[-1][0] <= value // powers[-1][0]:
        previous, count = powers[-1]
        powers.append((previous * previous, count * 2))
    removed = 0
    for divisor, count in reversed(powers):
        if value % divisor == 0:
            value //= divisor
            removed += count
    return value, removed


def _add_positive_power(powers: dict[int, Expr], base: int, exponent: Expr) -> None:
    if base == 1:
        return
    combined = powers.get(base, Integer(0)) + exponent
    if combined == 0:
        powers.pop(base, None)
    else:
        powers[base] = combined


def _collect_exponential_powers(
    argument: Expr, coefficient: Expr, powers: dict[Expr, Expr]
) -> bool:
    if coefficient.has(Float):
        return False
    if isinstance(argument, log):
        base = require_expression(argument.args[0], position=1)
        if not isinstance(base, Rational) or base <= 0:
            return False
        powers[base] = powers.get(base, Integer(0)) + coefficient
        return True
    if isinstance(argument, Add):
        return all(
            _collect_exponential_powers(require_expression(term, position=1), coefficient, powers)
            for term in argument.args
        )
    if isinstance(argument, Mul):
        candidates: list[Expr] = [factor for factor in argument.args if isinstance(factor, log)]
        if not candidates:
            candidates = [
                factor for factor in argument.args if isinstance(factor, Add) and factor.has(log)
            ]
        if candidates:
            selected = candidates[0]
            scale = coefficient * Mul(
                *(
                    require_expression(term, position=1)
                    for term in argument.args
                    if term is not selected
                )
            )
            return _collect_exponential_powers(
                require_expression(selected, position=1), scale, powers
            )
    return False


def symbolic_power(base: Expr, exponent: Expr) -> Expr:
    ensure_symbolic_power_within_budget(base, exponent)
    if base.is_zero is True and exponent.free_symbols and exponent.is_extended_positive is not True:
        if exponent.is_extended_real is False or exponent.is_negative is True:
            return nan
        return Piecewise(
            (Integer(1), Eq(exponent, Integer(0))),
            (Integer(0), Gt(exponent, Integer(0))),
            (nan, true),
        )
    return base**exponent
