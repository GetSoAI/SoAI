"""SoAI - Real functions with exact large-integer operands [backend/core/math/real_functions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from decimal import Decimal, Overflow, localcontext
from fractions import Fraction
from functools import partial
from typing import TYPE_CHECKING

from mpmath.ctx_mp import MPContext

from core.math.errors import MathExpressionError
from core.math.expression_limits import MAX_INTEGER_BITS
from core.math.symbolic_process import SYMBOLIC_WORKER_MODULE, read_symbolic_worker_result
from core.math.symbolic_requests import build_symbolic_worker_request
from core.meta.paths import get_backend_root
from core.system.commands import run_argv_capture
from core.timing.constants import CONTROL_TIMEOUT_SEC

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol

__all__ = ("build_real_functions", "floating_sign", "real_power")

_FLOAT_MAX_EXPONENT = 1023
_DECIMAL_DIGITS = 80
_LOG_GAMMA_WORKING_DIGITS = 50


def floating_sign(value: int | float) -> float:
    return math.copysign(1.0, value) if isinstance(value, float) else (-1.0 if value < 0 else 1.0)


def build_real_functions(
    *,
    deadline: MonotonicDeadline | None = None,
    cancellation_token: CancellationTokenProtocol | None = None,
) -> dict[str, Callable[..., float]]:
    functions: dict[str, Callable[[int | float], float]] = {
        "sqrt": math.sqrt,
        "cbrt": math.cbrt,
        "exp": math.exp,
        "expm1": math.expm1,
        "sin": math.sin,
        "cos": math.cos,
        "tan": math.tan,
        "asin": math.asin,
        "acos": math.acos,
        "atan": math.atan,
        "sinh": math.sinh,
        "cosh": math.cosh,
        "tanh": math.tanh,
        "asinh": math.asinh,
        "acosh": math.acosh,
        "atanh": math.atanh,
        "log1p": math.log1p,
        "gamma": math.gamma,
        "lgamma": _log_absolute_gamma,
        "erf": math.erf,
        "erfc": math.erfc,
        "radians": math.radians,
    }
    real_functions: dict[str, Callable[..., float]] = {
        name: partial(
            _real_call,
            name=name,
            function=function,
            deadline=deadline,
            cancellation_token=cancellation_token,
        )
        for name, function in functions.items()
    }
    real_functions["rad"] = real_functions["radians"]
    real_functions["hypot"] = _hypotenuse
    return real_functions


def _hypotenuse(*coordinates: int | float) -> float:
    if not any(
        isinstance(value, int) and value.bit_length() > sys.float_info.mant_dig
        for value in coordinates
    ):
        return math.hypot(*coordinates)
    ratios = [value.as_integer_ratio() for value in coordinates]
    common_exponent = max(denominator.bit_length() - 1 for _numerator, denominator in ratios)
    radicand = sum(
        (numerator << (common_exponent - denominator.bit_length() + 1)) ** 2
        for numerator, denominator in ratios
    )
    return _rounded_integer_root(radicand, 2, binary_scale=-common_exponent)


def _log_absolute_gamma(value: int | float) -> float:
    result = math.lgamma(value)
    if abs(result) >= 1:
        return result
    context = MPContext()
    context.dps = _LOG_GAMMA_WORKING_DIGITS
    return float(context.re(context.loggamma(value)))


def _real_call(
    value: int | float,
    *,
    name: str,
    function: Callable[[int | float], float],
    deadline: MonotonicDeadline | None,
    cancellation_token: CancellationTokenProtocol | None,
) -> float:
    if isinstance(value, int) and value.bit_length() > 53 and name in ("sin", "cos", "tan"):
        return _integer_trigonometric(
            value, name, deadline=deadline, cancellation_token=cancellation_token
        )
    if isinstance(value, int) and name in ("sqrt", "cbrt"):
        if value < 0 and name == "sqrt":
            raise ValueError("math domain error")
        root = _rounded_integer_root(abs(value), 2 if name == "sqrt" else 3)
        return -root if value < 0 else root
    if not isinstance(value, int) or value.bit_length() <= _FLOAT_MAX_EXPONENT:
        return function(value)
    if name in ("asin", "acos", "atanh") or (
        value < 0 and name in ("acosh", "log1p", "gamma", "lgamma")
    ):
        raise ValueError("math domain error")
    if name == "atan":
        return floating_sign(value) * math.pi / 2
    if name == "asinh":
        return floating_sign(value) * (math.log(abs(value)) + math.log(2))
    if name == "acosh" and value > 0:
        return math.log(value) + math.log(2)
    if name == "log1p" and value > 0:
        return math.log(value)
    if name in ("exp", "expm1") and value < 0:
        return 0.0 if name == "exp" else -1.0
    if name in ("tanh", "erf"):
        return floating_sign(value)
    if name == "erfc":
        return 0.0 if value > 0 else 2.0
    if name == "radians":
        return float(Fraction(value) * Fraction(math.pi) / 180)
    return function(value)


def _integer_trigonometric(
    value: int,
    name: str,
    *,
    deadline: MonotonicDeadline | None,
    cancellation_token: CancellationTokenProtocol | None,
) -> float:
    if cancellation_token is not None:
        cancellation_token.raise_if_cancelled()
    timeout_sec = CONTROL_TIMEOUT_SEC if deadline is None else deadline.remaining_seconds()
    if timeout_sec <= 0:
        raise TimeoutError("Numeric evaluation deadline expired")
    request = build_symbolic_worker_request(
        f"N({name}({hex(value)}),25)", None, timeout_sec=timeout_sec
    )
    if cancellation_token is not None:
        cancellation_token.raise_if_cancelled()
    if deadline is not None:
        timeout_sec = deadline.remaining_seconds()
        if timeout_sec <= 0:
            raise TimeoutError("Numeric evaluation deadline expired")
    captured = run_argv_capture(
        [sys.executable, "-m", SYMBOLIC_WORKER_MODULE],
        timeout=timeout_sec,
        stdin_text=request,
        cwd=get_backend_root(),
        deadline=deadline,
        cancellation_token=cancellation_token,
    )
    if deadline is not None and (captured.timed_out or deadline.expired()):
        raise TimeoutError("Numeric evaluation deadline expired")
    projection = read_symbolic_worker_result(captured, timeout_sec=timeout_sec)
    result = projection.get("result")
    if not isinstance(result, int | float) or isinstance(result, bool):
        raise MathExpressionError(
            "The trigonometric result could not be evaluated as a finite real number"
        )
    text = projection.get("result_text")
    if not isinstance(text, str):
        raise MathExpressionError("The trigonometric result has no decimal representation")
    return float(text)


def _rounded_integer_root(
    radicand: int, degree: int, *, reciprocal: bool = False, binary_scale: int = 0
) -> float:
    if not radicand:
        return 0.0
    binary_exponent = radicand.bit_length() - 1
    if reciprocal:
        binary_exponent = -binary_exponent - int(radicand != 1 << binary_exponent)
    root_exponent = binary_exponent // degree + binary_scale
    if root_exponent >= sys.float_info.max_exp:
        raise OverflowError("root exceeds the floating-point range")
    smallest_step = sys.float_info.min_exp - sys.float_info.mant_dig
    if root_exponent < smallest_step - 1:
        return 0.0
    step = max(root_exponent - sys.float_info.mant_dig + 1, smallest_step)
    numerator, denominator = (1, radicand) if reciprocal else (radicand, 1)
    scaled_step = step - binary_scale
    numerator <<= max(-scaled_step * degree, 0)
    denominator <<= max(scaled_step * degree, 0)
    units = numerator // denominator
    if degree == 3:
        significand = int(math.cbrt(units))
        while significand**3 > units:
            significand -= 1
        while (significand + 1) ** 3 <= units:
            significand += 1
    else:
        significand = units
        for _ in range(degree.bit_length() - 1):
            significand = math.isqrt(significand)
    distance = (numerator << degree) - denominator * (2 * significand + 1) ** degree
    if distance > 0 or (distance == 0 and significand % 2):
        significand += 1
    return math.ldexp(float(significand), step)


def _fractional_power_at_float_precision(base: int, exponent: float) -> float:
    with localcontext() as context:
        context.prec = _DECIMAL_DIGITS
        number = Decimal(base)
        multiplier = Decimal(exponent)
        logarithm = context.ln(number)
        low_log, high_log = context.next_minus(logarithm), context.next_plus(logarithm)
        if multiplier < 0:
            low_log, high_log = high_log, low_log
        low_log = context.next_minus(low_log * multiplier)
        high_log = context.next_plus(high_log * multiplier)
        below = float(context.next_minus(context.exp(low_log)))
        above = float(context.next_plus(context.exp(high_log)))
        if below == above:
            return above

        power, degree = exponent.as_integer_ratio()
        reduced = base
        while degree > 1:
            root = math.isqrt(reduced)
            if root * root != reduced:
                break
            reduced, degree = root, degree // 2
        if degree <= sys.float_info.max_exp:
            return _rounded_integer_root(reduced ** abs(power), degree, reciprocal=power < 0)

        with localcontext() as midpoint_context:
            midpoint_context.prec = sys.float_info.max_exp + sys.float_info.mant_dig + 2
            high = Decimal(1 << sys.float_info.max_exp) if math.isinf(above) else Decimal(above)
            midpoint = (Decimal(below) + high) / 2
        number = Decimal(reduced)
        limit = max(_DECIMAL_DIGITS * 2, reduced.bit_length() + _DECIMAL_DIGITS)
        while context.prec <= limit:
            lhs = context.ln(number)
            rhs = context.ln(midpoint)
            lo, hi = context.next_minus(lhs), context.next_plus(lhs)
            if power < 0:
                lo, hi = hi, lo
            if context.next_plus(hi * power) < context.next_minus(context.next_minus(rhs) * degree):
                return below
            if context.next_minus(lo * power) > context.next_plus(context.next_plus(rhs) * degree):
                return above
            context.prec *= 2
    raise MathExpressionError(
        "The power could not be rounded within the calculation precision budget"
    )


def real_power(base: int | float, exponent: int | float) -> float:
    if (
        isinstance(base, int)
        and base > 0
        and isinstance(exponent, float)
        and not exponent.is_integer()
    ):
        power, degree = exponent.as_integer_ratio()
        lower_exponent = (base.bit_length() - 1) * abs(power) // degree
        if power > 0 and lower_exponent >= sys.float_info.max_exp:
            raise OverflowError("power exceeds the floating-point range")
        if power < 0 and lower_exponent >= sys.float_info.mant_dig - sys.float_info.min_exp + 1:
            return 0.0
        if degree * (sys.float_info.mant_dig + 1) <= MAX_INTEGER_BITS:
            return _rounded_integer_root(base ** abs(power), degree, reciprocal=power < 0)
        if base.bit_length() > sys.float_info.mant_dig:
            return _fractional_power_at_float_precision(base, exponent)
    if isinstance(base, int) and base.bit_length() > sys.float_info.mant_dig:
        if isinstance(exponent, int) or exponent.is_integer():
            integral = int(exponent)
            lower_bits = (base.bit_length() - 1) * abs(integral)
            if integral >= 0:
                if lower_bits >= sys.float_info.max_exp:
                    raise OverflowError("power exceeds the floating-point range")
                return float(base**integral)
            if lower_bits >= sys.float_info.mant_dig - sys.float_info.min_exp + 1:
                return -0.0 if base < 0 and integral % 2 else 0.0
            return float(Fraction(1, base**-integral))
    elif not (isinstance(exponent, int) and exponent.bit_length() > sys.float_info.mant_dig):
        return math.pow(base, exponent)
    try:
        with localcontext() as context:
            context.prec = _DECIMAL_DIGITS
            return float(context.power(Decimal(base), Decimal(exponent)))
    except Overflow as exception:
        raise OverflowError("power exceeds the floating-point range") from exception
