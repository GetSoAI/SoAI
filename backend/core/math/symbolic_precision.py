"""SoAI - Bounded accuracy requirements for symbolic numerical evaluation [backend/core/math/symbolic_precision.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from fractions import Fraction
from typing import TYPE_CHECKING, overload

from sympy import (
    Add,
    Basic,
    Expr,
    Float,
    I,
    ImmutableMatrix,
    N,
    Rational,
    acos,
    acosh,
    asin,
    asinh,
    atanh,
    log,
    nan,
    oo,
    zoo,
)
from sympy.core.evalf import PrecisionExhausted

from core.math.errors import MathExpressionError
from core.math.expression_limits import MAX_INTEGER_BITS, MAX_PROGRAM_NODES, MAX_RESULT_DIGITS
from core.math.symbolic_complex_expansion import (
    ComplexDecompositionLimit,
    bounded_complex_norm_offset,
    complex_power_expansion_is_bounded,
    rectangular_numeric_components,
)
from core.math.symbolic_component_precision import evaluate_component_precision, reduce_exact_sum
from core.math.symbolic_gamma_precision import GAMMA_FAMILY_FUNCTIONS, gamma_function_pole_offsets
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    float_precision_bits,
    require_expressions,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = (
    "ACCURACY_SENSITIVE_FUNCTIONS",
    "bounded_float_rational",
    "bounded_float_replacements",
    "bounded_rectangular_rationals",
    "evaluate_symbolic_float",
    "evaluate_symbolic_precision",
    "logarithm_norm_offset",
    "stable_real_sum",
)

ACCURACY_SENSITIVE_FUNCTIONS = (log, acos, acosh, asin, asinh, atanh, *GAMMA_FAMILY_FUNCTIONS)
_ACCURACY_GUARD_DIGITS = 50
_ACCURACY_MESSAGE = "Numerical evaluation could not reach the required accuracy; simplify the expression or use exact algebra to reduce cancellation"


def stable_real_sum(values: Sequence[Expr]) -> Expr:
    flattened: list[Expr] = []
    pending = list(values)
    while pending:
        if len(flattened) + len(pending) > MAX_PROGRAM_NODES:
            raise MathExpressionError(_ACCURACY_MESSAGE)
        value = pending.pop()
        if isinstance(value, Add):
            pending.extend(require_expressions(value.args))
        else:
            flattened.append(value)
    values = flattened
    floats = [value for value in values if isinstance(value, Float)]
    if not floats or any(value in (oo, -oo, zoo, nan) for value in values):
        return reduce_exact_sum(Add(*values))
    precision = max(float_precision_bits(value) for value in floats)
    remaining = [value for value in values if not isinstance(value, Rational | Float)]
    terms: list[Rational | Float] = [value for value in values if isinstance(value, Rational)]
    terms.extend(_combine_float_terms(floats, precision))
    exact = _bounded_rational_sum(terms)
    if exact is not None:
        total = Rational(exact.numerator, exact.denominator)
        source = _exact_binary_float(int(total.p), 0) if total.q == 1 and total.p != 0 else total
        rounded = Float(source, precision=precision)
        return Add(
            *remaining, total if remaining and bounded_float_rational(rounded) != total else rounded
        )
    if remaining:
        return Add(*remaining, *terms, evaluate=False)
    evaluated = evaluate_symbolic_float(Add(*remaining, *terms, evaluate=False), precision)
    if isinstance(evaluated, Rational | Float):
        return Float(evaluated, precision=precision)
    raise MathExpressionError(_ACCURACY_MESSAGE)


def evaluate_symbolic_float(value: Expr, precision: int) -> Expr:
    evaluated = evaluate_symbolic_precision(value, math.ceil(precision * math.log10(2)) + 2)
    if evaluated.has(*UNEVALUATED_SYMBOLIC_TYPES) or not complex_power_expansion_is_bounded(
        evaluated
    ):
        raise ComplexDecompositionLimit()
    components = evaluated.as_real_imag()
    if any(
        not isinstance(component, Float | Rational) and component not in (nan, oo, -oo, zoo)
        for component in components
    ):
        raise MathExpressionError(_ACCURACY_MESSAGE)
    real, imaginary = (
        (
            Float(component, precision=precision)
            if isinstance(component, Float) or isinstance(component, Rational) and component != 0
            else component
        )
        for component in components
    )
    return real + I * imaginary


def _combine_float_terms(values: Sequence[Float], precision: int) -> list[Float]:
    grouped: dict[int, int] = {}
    for value in values:
        arguments, _options = value.__getnewargs_ex__()
        sign, hexadecimal, exponent, _bits = arguments[0]
        mantissa = int(hexadecimal, 16) * (-1 if sign else 1)
        grouped[exponent] = grouped.get(exponent, 0) + mantissa
    combined: list[Float] = []
    total = 0
    scale = 0
    for exponent, mantissa in sorted(grouped.items(), reverse=True):
        if not mantissa:
            continue
        if total and scale - exponent + abs(total).bit_length() >= MAX_INTEGER_BITS:
            combined.append(_exact_binary_float(total, scale, precision))
            total = 0
        total = (total << (scale - exponent)) + mantissa if total else mantissa
        scale = exponent
    if total:
        combined.append(_exact_binary_float(total, scale, precision))
    return combined


def _exact_binary_float(mantissa: int, exponent: int, precision: int = 0) -> Float:
    return Float(
        (int(mantissa < 0), abs(mantissa), exponent),
        precision=max(precision, abs(mantissa).bit_length()),
    )


def _bounded_rational_sum(values: Sequence[Rational | Float]) -> Fraction | None:
    total = Fraction(0)
    for value in values:
        if isinstance(value, Float):
            rational = bounded_float_rational(value)
            if rational is None:
                return None
        else:
            rational = value
        numerator, denominator = int(rational.p), int(rational.q)
        common = math.gcd(total.denominator, denominator)
        scale = denominator // common
        if (
            max(
                total.denominator.bit_length() + scale.bit_length(),
                abs(total.numerator).bit_length() + scale.bit_length(),
                abs(numerator).bit_length() + (total.denominator // common).bit_length(),
            )
            >= MAX_INTEGER_BITS
        ):
            return None
        total += Fraction(numerator, denominator)
    return total


def bounded_float_rational(value: Float) -> Rational | None:
    arguments, _options = value.__getnewargs_ex__()
    _sign, _mantissa, exponent, bits = arguments[0]
    return None if max(bits + exponent, -exponent) >= MAX_INTEGER_BITS else Rational(value)


def bounded_float_replacements(value: Basic) -> dict[Basic, Basic]:
    replacements: dict[Basic, Basic] = {}
    for number in value.atoms(Float):
        rational = bounded_float_rational(number)
        if rational is None:
            raise ComplexDecompositionLimit()
        replacements[number] = rational
    return replacements


def bounded_rectangular_rationals(value: Expr) -> tuple[Rational, Rational] | None:
    components = rectangular_numeric_components(value)
    if components is None:
        return None
    real, imaginary = (
        bounded_float_rational(component) if isinstance(component, Float) else component
        for component in components
    )
    if isinstance(real, Rational) and isinstance(imaginary, Rational):
        return real, imaginary
    return None


def logarithm_norm_offset(value: Expr) -> Expr:
    if not complex_power_expansion_is_bounded(value):
        raise ComplexDecompositionLimit()
    components = bounded_rectangular_rationals(value)
    offset = (
        bounded_complex_norm_offset(value)
        if components is None
        else components[0] ** 2 + components[1] ** 2 - 1
    )
    if components is None and offset.is_zero is True and rectangular_numeric_components(value):
        raise MathExpressionError(_ACCURACY_MESSAGE)
    return offset


@overload
def evaluate_symbolic_precision(
    value: Expr, digits: int, *, absolute_error: bool = False
) -> Expr: ...


@overload
def evaluate_symbolic_precision(
    value: ImmutableMatrix, digits: int, *, absolute_error: bool = False
) -> ImmutableMatrix: ...


def evaluate_symbolic_precision(
    value: Expr | ImmutableMatrix, digits: int, *, absolute_error: bool = False
) -> Expr | ImmutableMatrix:
    try:
        working_digits = digits + _additional_working_digits(value, {})
        maximum = _maximum_working_digits()
        if working_digits > maximum:
            raise MathExpressionError(_ACCURACY_MESSAGE)
        evaluated = evaluate_component_precision(
            value,
            working_digits,
            maxn=maximum,
            chop=10.0**-digits if absolute_error else False,
        )
        if isinstance(value, Expr) and not value.free_symbols:
            if (
                not absolute_error
                and isinstance(evaluated, Expr)
                and evaluated.is_zero is True
                and value.is_zero is False
            ):
                raise MathExpressionError(_ACCURACY_MESSAGE)
        return N(evaluated, digits) if working_digits != digits else evaluated
    except (PrecisionExhausted, ValueError) as exception:
        raise MathExpressionError(_ACCURACY_MESSAGE) from exception


def _additional_working_digits(value: Basic, completed: dict[Expr, int]) -> int:
    additional = 0
    for function in value.atoms(*ACCURACY_SENSITIVE_FUNCTIONS):
        argument = function.args[0]
        if (
            not isinstance(argument, Expr)
            or argument.free_symbols
            or argument.has(*UNEVALUATED_SYMBOLIC_TYPES, nan, oo, -oo, zoo)
        ):
            continue
        if not complex_power_expansion_is_bounded(argument):
            raise ComplexDecompositionLimit()
        offsets: tuple[Expr, ...]
        if isinstance(function, log):
            offsets = (logarithm_norm_offset(argument),)
        elif isinstance(function, GAMMA_FAMILY_FUNCTIONS):
            offsets = gamma_function_pole_offsets(function, evaluate=evaluate_symbolic_precision)
        elif isinstance(function, asinh):
            offsets = (argument - I, argument + I)
        else:
            offsets = (argument - 1, argument + 1)
        for offset in offsets:
            if offset not in completed:
                completed[offset] = _offset_working_digits(offset, completed)
            additional = max(additional, completed[offset])
    return additional


def _offset_working_digits(value: Expr, completed: dict[Expr, int]) -> int:
    if value.is_zero is True:
        return 0
    magnitude = value
    if not isinstance(value, Rational):
        precision = _ACCURACY_GUARD_DIGITS + _additional_working_digits(value, completed)
        maximum = _maximum_working_digits()
        if precision > maximum:
            raise MathExpressionError(_ACCURACY_MESSAGE)
        components = N(value, precision, maxn=maximum, strict=True).as_real_imag()
        if any(not isinstance(component, Rational | Float) for component in components):
            raise MathExpressionError(_ACCURACY_MESSAGE)
        magnitude = max(abs(component) for component in components)
    if magnitude.is_zero is True:
        raise MathExpressionError(_ACCURACY_MESSAGE)
    if isinstance(magnitude, Rational):
        missing_bits = max(0, int(magnitude.q).bit_length() - abs(int(magnitude.p)).bit_length())
    elif isinstance(magnitude, Float):
        arguments, _options = magnitude.__getnewargs_ex__()
        _sign, _mantissa, exponent, bits = arguments[0]
        missing_bits = max(0, -exponent - bits)
    else:
        raise MathExpressionError(_ACCURACY_MESSAGE)
    return math.ceil(missing_bits * math.log10(2)) + _ACCURACY_GUARD_DIGITS if missing_bits else 0


def _maximum_working_digits() -> int:
    return MAX_RESULT_DIGITS + math.ceil(MAX_INTEGER_BITS * math.log10(2)) + _ACCURACY_GUARD_DIGITS
