"""SoAI - Bounded interval certificates for compact stored matrix constants [backend/core/math/symbolic_matrix_intervals.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from mpmath.ctx_iv import MPIntervalContext
from sympy import (
    Add,
    Basic,
    E,
    Expr,
    FallingFactorial,
    Float,
    I,
    Mul,
    Pow,
    Rational,
    acos,
    acosh,
    asin,
    asinh,
    atan,
    atanh,
    binomial,
    cos,
    cosh,
    default_sort_key,
    erf,
    erfc,
    exp,
    factorial,
    gamma,
    log,
    pi,
    sign,
    sin,
    sinh,
    tan,
    tanh,
)

from core.math.errors import MathExpressionError
from core.math.expression_limits import MAX_INTEGER_BITS, MAX_NESTING_DEPTH_LIMIT, MAX_PROGRAM_NODES
from core.math.symbolic_gamma_precision import gamma_function_arguments
from core.math.symbolic_precision import bounded_float_rational
from core.math.symbolic_values import float_precision_bits, require_expression

if TYPE_CHECKING:
    from collections.abc import Mapping

    from mpmath.ctx_iv import ivmpc, ivmpf

    type IntervalValue = ivmpf | ivmpc

__all__ = ("compact_float_constants", "certified_interval_zero")

_CERTIFICATE_MESSAGE = "The matrix zero decision could not be certified within the working budget; simplify the matrix or use exact entries"
_INTERVAL_FUNCTIONS = (
    sin,
    cos,
    tan,
    exp,
    log,
    sinh,
    cosh,
    tanh,
    asin,
    acos,
    atan,
    asinh,
    acosh,
    atanh,
    gamma,
    erf,
    erfc,
    sign,
)


def compact_float_constants(value: Basic) -> tuple[Float, ...]:
    return tuple(
        sorted(
            (number for number in value.atoms(Float) if bounded_float_rational(number) is None),
            key=default_sort_key,
        )
    )


def certified_interval_zero(value: Expr, constants: Mapping[Basic, Float]) -> bool | None:
    if value == 0:
        return True
    if value.free_symbols - constants.keys():
        return value.is_zero
    if not value.free_symbols and (known := _symbolic_zero_decision(value)) is not None:
        return known
    initial = min(
        MAX_INTEGER_BITS,
        max(128, max(map(float_precision_bits, constants.values()), default=0) + 64),
    )
    precisions = dict.fromkeys(
        (
            initial,
            min(initial * 4, MAX_INTEGER_BITS),
            min(initial * 16, MAX_INTEGER_BITS),
            MAX_INTEGER_BITS,
        )
    )
    for precision in precisions:
        context = MPIntervalContext()
        context.prec = precision
        found = _interval_value(value, context, constants, {}, 0)
        if any(
            endpoint in component
            for endpoint in (context.inf, context.ninf)
            for component in (found.real, found.imag)
        ):
            continue
        if isinstance(value, gamma):
            return False
        if found.real == 0 and found.imag == 0:
            return True
        if 0 not in found.real or 0 not in found.imag:
            return False
    raise MathExpressionError(_CERTIFICATE_MESSAGE)


def _symbolic_zero_decision(value: Expr) -> bool | None:
    operations = value.atoms(erf, erfc)
    if not operations:
        return value.is_zero
    context = MPIntervalContext()
    cache: dict[Expr, IntervalValue] = {}
    for operation in operations:
        operand = require_expression(operation.args[0], position=1)
        try:
            argument = _interval_value(operand, context, {}, cache, 0)
        except MathExpressionError:
            return None
        limit = MAX_INTEGER_BITS if argument.imag == 0 else MAX_INTEGER_BITS.bit_length()
        if not (-limit < argument.real < limit and -limit < argument.imag < limit):
            return None
    return value.is_zero


def _interval_value(
    original: Expr,
    context: MPIntervalContext,
    constants: Mapping[Basic, Float],
    cache: dict[Expr, IntervalValue],
    depth: int,
) -> IntervalValue:
    if original in cache:
        return cache[original]
    if len(cache) >= MAX_PROGRAM_NODES or depth >= MAX_NESTING_DEPTH_LIMIT:
        raise MathExpressionError(_CERTIFICATE_MESSAGE)
    value = constants.get(original, original)
    found: IntervalValue
    if not value.free_symbols and not value.has(erf, erfc) and value.is_zero is True:
        found = context.mpf(0)
    elif isinstance(value, Rational):
        found = context.mpf(int(value.p)) / context.mpf(int(value.q))
    elif isinstance(value, Float):
        float_arguments, _options = value.__getnewargs_ex__()
        negative, hexadecimal, binary_exponent, _bits = float_arguments[0]
        mantissa = int(hexadecimal, 16) * (-1 if negative else 1)
        found = context.mpf(mantissa) * context.power(2, binary_exponent)
    elif value == I:
        found = context.mpc(0, 1)
    elif value == pi:
        found = context.pi
    elif value == E:
        found = context.e
    elif isinstance(value, Add | Mul):
        found = context.mpf(0 if isinstance(value, Add) else 1)
        for operand in value.args:
            part = _interval_value(
                require_expression(operand, position=1), context, constants, cache, depth + 1
            )
            found = found + part if isinstance(value, Add) else found * part
    elif isinstance(value, Pow) and isinstance(value.exp, Rational):
        power_bits = max(abs(int(value.exp.p)).bit_length(), int(value.exp.q).bit_length())
        if power_bits > MAX_PROGRAM_NODES:
            raise MathExpressionError(_CERTIFICATE_MESSAGE)
        base = _interval_value(value.base, context, constants, cache, depth + 1)
        exponent = _interval_value(value.exp, context, constants, cache, depth + 1)
        found = context.power(base, exponent)
    elif isinstance(value, factorial | binomial | FallingFactorial):
        arguments = gamma_function_arguments(value)
        if not arguments:
            raise MathExpressionError(_CERTIFICATE_MESSAGE)
        parts = tuple(
            _interval_value(gamma(argument, evaluate=False), context, constants, cache, depth + 1)
            for argument in arguments
        )
        found = parts[0]
        for part in parts[1:]:
            found = found / part
    elif isinstance(value, _INTERVAL_FUNCTIONS):
        if len(value.args) != 1:
            raise MathExpressionError(_CERTIFICATE_MESSAGE)
        function_operand = require_expression(value.args[0], position=1)
        if function_operand.free_symbols & constants.keys():
            raise MathExpressionError(_CERTIFICATE_MESSAGE)
        argument = _interval_value(function_operand, context, constants, cache, depth + 1)
        found = _function_interval(value, argument, context)
    else:
        raise MathExpressionError(_CERTIFICATE_MESSAGE)
    cache[original] = found
    return found


def _function_interval(
    value: Expr, argument: IntervalValue, context: MPIntervalContext
) -> IntervalValue:
    if isinstance(value, sin):
        return context.sin(argument)
    if isinstance(value, cos):
        return context.cos(argument)
    if isinstance(value, exp):
        return context.exp(argument)
    if isinstance(value, log):
        return context.ln(argument)
    if isinstance(value, tan):
        return context.sin(argument) / context.cos(argument)
    one, two = context.mpf(1), context.mpf(2)
    if isinstance(value, sign):
        if any(
            endpoint in component
            for endpoint in (context.inf, context.ninf)
            for component in (argument.real, argument.imag)
        ):
            raise MathExpressionError(_CERTIFICATE_MESSAGE)
        if argument.imag == 0:
            if argument.real > 0:
                return one
            if argument.real < 0:
                return -one
        bound = context.mpf((-1, 1))
        return context.mpc(bound, bound)
    if isinstance(value, sinh | cosh | tanh):
        positive, negative = context.exp(argument), context.exp(-argument)
        if isinstance(value, sinh):
            return (positive - negative) / two
        if isinstance(value, cosh):
            return (positive + negative) / two
        return (positive - negative) / (positive + negative)
    if isinstance(value, gamma):
        return _gamma_interval(argument, context)
    if argument.imag != 0:
        raise MathExpressionError(_CERTIFICATE_MESSAGE)
    real = argument.real
    if isinstance(value, erf | erfc):
        return _error_function_interval(real, context, complementary=isinstance(value, erfc))
    half = one / two
    if isinstance(value, atan):
        return context.ln(context.mpc(1, real)).imag
    if isinstance(value, asin | acos) and -1 <= real <= 1:
        root = context.power(one - real * real, half)
        if root.imag != 0:
            raise MathExpressionError(_CERTIFICATE_MESSAGE)
        angle = context.ln(context.mpc(root.real, real)).imag
        return context.pi / two - angle if isinstance(value, acos) else angle
    if isinstance(value, asin | acos) and (real > 1 or real < -1):
        magnitude = -real if real < -1 else real
        height = context.ln(magnitude + context.power(magnitude * magnitude - one, half))
        if height.imag != 0:
            raise MathExpressionError(_CERTIFICATE_MESSAGE)
        bound = context.mpf((-1, 1))
        width = context.pi if isinstance(value, acos) else context.pi / two
        return context.mpc(bound * width, bound * height.real)
    if isinstance(value, asinh):
        if real > 0:
            return context.ln(real + context.power(real * real + one, half))
        if real < 0:
            return -context.ln(-real + context.power(real * real + one, half))
    if isinstance(value, acosh) and real >= 1:
        return context.ln(real + context.power(real - one, half) * context.power(real + one, half))
    if isinstance(value, atanh) and -1 < real < 1:
        return (context.ln(one + real) - context.ln(one - real)) / two
    raise MathExpressionError(_CERTIFICATE_MESSAGE)


def _error_function_interval(
    argument: ivmpf, context: MPIntervalContext, *, complementary: bool
) -> ivmpf:
    if context.inf in argument or context.ninf in argument:
        raise MathExpressionError(_CERTIFICATE_MESSAGE)
    if argument == 0:
        return context.mpf(1 if complementary else 0)
    one, two = context.mpf(1), context.mpf(2)
    lower, upper = argument.a, argument.b
    if complementary:
        lower_tail = _gaussian_interval(upper + one, context) if upper > 0 else one
        upper_tail = (
            _gaussian_interval(lower, context)
            if lower >= 0
            else two - _gaussian_interval(one - lower, context)
        )
        return context.mpf((lower_tail.a, upper_tail.b))
    if argument > 0 or argument < 0:
        magnitude = lower if argument > 0 else -upper
        anchor = magnitude if magnitude < 1 else one
        bound = anchor * context.exp(-context.power(anchor, 2)).real
        positive = context.mpf((bound.a, 1))
        return positive if argument > 0 else -positive
    return context.mpf((-1, 1))


def _gaussian_interval(argument: ivmpf, context: MPIntervalContext) -> ivmpf:
    limit = context.mpf(MAX_INTEGER_BITS)
    clamped = argument.b > limit
    bounded = limit if argument.a > limit else argument.a if clamped else argument
    value = context.exp(-context.power(bounded, 2)).real
    return context.mpf((0, value.b)) if clamped else value


def _gamma_interval(argument: IntervalValue, context: MPIntervalContext) -> IntervalValue:
    if any(
        endpoint in component
        for endpoint in (context.inf, context.ninf)
        for component in (argument.real, argument.imag)
    ):
        raise MathExpressionError(_CERTIFICATE_MESSAGE)
    one = context.mpf(1)
    if argument.imag == 0:
        real = argument.real
        if 0 < real < MAX_INTEGER_BITS:
            return context.gamma(real)
        if -MAX_INTEGER_BITS < real < 0:
            return context.pi / (context.sin(context.pi * real) * context.gamma(one - real))
        raise MathExpressionError(_CERTIFICATE_MESSAGE)
    shifted, scale = argument, one
    half = one / context.mpf(2)
    for _offset in range(MAX_NESTING_DEPTH_LIMIT):
        real = shifted.real
        if 0 < real < MAX_INTEGER_BITS:
            bound = context.mpf((-1, 1)) * context.gamma(real) / scale
            return context.mpc(bound, bound)
        norm = context.power(real, 2) + context.power(shifted.imag, 2)
        if norm.imag != 0 or not norm.real > 0:
            raise MathExpressionError(_CERTIFICATE_MESSAGE)
        length = context.power(norm.real, half)
        if length.imag != 0:
            raise MathExpressionError(_CERTIFICATE_MESSAGE)
        scale = scale * length.real
        shifted = shifted + one
    raise MathExpressionError(_CERTIFICATE_MESSAGE)
