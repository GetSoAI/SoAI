"""SoAI - Symbolic adapters for functions shared with numeric mode [backend/core/math/symbolic_functions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast
import math
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from sympy import (
    Abs,
    Add,
    Expr,
    Float,
    ImmutableMatrix,
    Integer,
    Le,
    Max,
    Min,
    Mod,
    acos,
    acosh,
    asin,
    asinh,
    atan,
    atan2,
    atanh,
    ceiling,
    cos,
    cosh,
    erf,
    erfc,
    exp,
    factorial,
    false,
    floor,
    gamma,
    log,
    pi,
    real_root,
    sign,
    sin,
    sinh,
    sqrt,
    tan,
    tanh,
)

from core.math.allowed_symbols import CLAMP_BOUNDS_MESSAGE, ensure_logarithm_base
from core.math.errors import MathDomainError
from core.math.exact_integers import (
    coerce_non_negative_integral_argument,
    exact_least_common_multiple,
)
from core.math.symbolic_bindings import transform_deferred
from core.math.symbolic_function_endpoints import preserve_function_endpoints
from core.math.symbolic_native_admission import (
    ensure_symbolic_function_within_budget,
)
from core.math.symbolic_operations import build_symbolic_operations
from core.math.symbolic_operators import (
    apply_symbolic_binary_operator,
    reduce_symbolic_arguments,
)
from core.math.symbolic_stable_functions import stable_numeric_function
from core.math.symbolic_stable_gamma import evaluate_stable_combinatorial
from core.math.symbolic_values import require_expression, require_expressions

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Basic

    from core.math.symbolic_values import DomainRestriction, SymbolicValue

__all__ = ("RESTRICTED_ARITHMETIC_FUNCTIONS", "build_symbolic_functions")

RESTRICTED_ARITHMETIC_FUNCTIONS = frozenset({"sum", "prod", "mean", "pct", "hypot"})
_INTEGER_SYMBOLS_MESSAGE = "this function works on integers; substitute integer values for the symbols first, or use factor and cancel for polynomials"


def build_symbolic_functions() -> dict[str, Callable[..., SymbolicValue]]:
    unary_functions: dict[str, Callable[..., Expr]] = {
        "abs": Abs,
        "sign": sign,
        "floor": floor,
        "ceil": ceiling,
        "sqrt": sqrt,
        "exp": _exponential,
        "ln": log,
        "sin": sin,
        "cos": cos,
        "tan": tan,
        "asin": asin,
        "acos": acos,
        "atan": atan,
        "sinh": sinh,
        "cosh": cosh,
        "tanh": tanh,
        "asinh": asinh,
        "acosh": acosh,
        "atanh": atanh,
        "gamma": _gamma,
        "erf": erf,
        "erfc": erfc,
    }
    functions: dict[str, Callable[..., SymbolicValue]] = {
        name: partial(_apply_unary, function=function, original=partial(function, evaluate=False))
        for name, function in unary_functions.items()
    }
    functions.update(
        {
            "cbrt": _cube_root,
            "log": _logarithm,
            "log10": partial(_logarithm, base=Integer(10)),
            "log2": partial(_logarithm, base=Integer(2)),
            "pct": _percentage,
            "clamp": _clamp,
            "hypot": _hypotenuse,
            "min": _minimum,
            "max": _maximum,
            "atan2": _two_argument_arctangent,
            "degrees": partial(_scale, factor=180 / pi),
            "deg": partial(_scale, factor=180 / pi),
            "radians": partial(_scale, factor=pi / 180),
            "rad": partial(_scale, factor=pi / 180),
            "factorial": _factorial,
            "comb": _combinations,
            "perm": _permutations,
            "gcd": _greatest_common_divisor,
            "lcm": _least_common_multiple,
            "sum": _sum,
            "prod": _product,
            "mean": _mean,
        }
    )
    functions.update(build_symbolic_operations())
    return functions


def _apply_unary(
    value: SymbolicValue,
    *,
    function: Callable[[Expr], Expr],
    original: Callable[[Expr], Expr],
) -> Expr:
    return require_expression(
        transform_deferred(
            require_expression(value, position=1),
            lambda masked: _evaluate_unary(
                require_expression(masked, position=1), function=function, original=original
            ),
        ),
        position=1,
    )


def _evaluate_unary(
    value: Expr, *, function: Callable[[Expr], Expr], original: Callable[[Expr], Expr]
) -> Expr:
    held = original(value)
    stable = stable_numeric_function(held)
    return preserve_function_endpoints(held, function(value) if stable is None else stable)


def _cube_root(value: SymbolicValue) -> Expr:
    return _apply_unary(
        value,
        function=partial(real_root, n=3),
        original=partial(real_root, n=3, evaluate=False),
    )


def _logarithm(value: SymbolicValue, base: SymbolicValue | None = None) -> Expr:
    argument = require_expression(value, position=1)
    if base is None:
        return _natural_logarithm(argument)
    resolved_base = require_expression(base, position=2)
    ensure_logarithm_base(resolved_base)
    numerator = stable_numeric_function(log(argument, evaluate=False))
    denominator = stable_numeric_function(log(resolved_base, evaluate=False))
    if numerator is None and denominator is None:
        return log(argument, resolved_base)
    return (log(argument) if numerator is None else numerator) / (
        log(resolved_base) if denominator is None else denominator
    )


def _natural_logarithm(value: Expr) -> Expr:
    stable = stable_numeric_function(log(value, evaluate=False))
    return log(value) if stable is None else stable


def _percentage(
    percent: SymbolicValue, value: SymbolicValue, *, restrictions: list[DomainRestriction]
) -> Basic:
    fraction = apply_symbolic_binary_operator(
        ast.Div(), require_expression(percent, position=1), Integer(100), restrictions=restrictions
    )
    return apply_symbolic_binary_operator(
        ast.Mult(), fraction, require_expression(value, position=2), restrictions=restrictions
    )


def _clamp(value: SymbolicValue, low: SymbolicValue, high: SymbolicValue) -> Expr:
    low_bound = require_expression(low, position=2)
    high_bound = require_expression(high, position=3)
    if Le(low_bound, high_bound) == false or (high_bound - low_bound).is_negative is True:
        raise MathDomainError(CLAMP_BOUNDS_MESSAGE)
    return Min(Max(require_expression(value, position=1), low_bound), high_bound)


def _hypotenuse(*values: SymbolicValue, restrictions: list[DomainRestriction]) -> Expr:
    expressions = require_expressions(values)
    if not any(isinstance(value, ImmutableMatrix) for value in expressions):
        return sqrt(Add(*(value**2 for value in expressions)))
    squares = [
        (
            apply_symbolic_binary_operator(ast.Pow(), value, Integer(2), restrictions=restrictions)
            if isinstance(value, ImmutableMatrix)
            else value**2
        )
        for value in expressions
    ]
    total = reduce_symbolic_arguments(ast.Add(), squares, restrictions=restrictions)
    return sqrt(require_expression(total, position=1))


def _minimum(*values: SymbolicValue) -> Expr:
    return Min(*require_expressions(values))


def _maximum(*values: SymbolicValue) -> Expr:
    return Max(*require_expressions(values))


def _two_argument_arctangent(ordinate: SymbolicValue, abscissa: SymbolicValue) -> Expr:
    vertical = require_expression(ordinate, position=1)
    horizontal = require_expression(abscissa, position=2)
    return preserve_function_endpoints(
        atan2(vertical, horizontal, evaluate=False), atan2(vertical, horizontal)
    )


def _scale(value: SymbolicValue, *, factor: Expr) -> Expr:
    return require_expression(value, position=1) * factor


def _require_count_domain(value: Expr, *, description: str) -> None:
    if isinstance(value, Float) and value.is_negative is True and Mod(value, 1).is_zero is True:
        raise MathDomainError(f"{description} must be a non-negative integer")
    if isinstance(value, Integer):
        try:
            coerce_non_negative_integral_argument(int(value), description=description)
        except ValueError as exception:
            raise MathDomainError(str(exception)) from exception


def _gamma(argument: Expr, *, evaluate: bool = True) -> Expr:
    ensure_symbolic_function_within_budget("gamma", (argument,))
    return gamma(argument, evaluate=evaluate)


def _exponential(argument: Expr, *, evaluate: bool = True) -> Expr:
    ensure_symbolic_function_within_budget("exp", (argument,))
    return exp(argument, evaluate=evaluate)


def _factorial(value: SymbolicValue) -> Expr:
    argument = require_expression(value, position=1)
    _require_count_domain(argument, description="n")
    ensure_symbolic_function_within_budget("factorial", (argument,))
    stable = stable_numeric_function(factorial(argument, evaluate=False))
    return factorial(argument) if stable is None else stable


def _combinations(total: SymbolicValue, chosen: SymbolicValue) -> Expr:
    total_expression = require_expression(total, position=1)
    chosen_expression = require_expression(chosen, position=2)
    _require_count_domain(total_expression, description="n")
    _require_count_domain(chosen_expression, description="k")
    return evaluate_stable_combinatorial("binomial", total_expression, chosen_expression)


def _permutations(total: SymbolicValue, chosen: SymbolicValue) -> Expr:
    total_expression = require_expression(total, position=1)
    chosen_expression = require_expression(chosen, position=2)
    _require_count_domain(total_expression, description="n")
    _require_count_domain(chosen_expression, description="k")
    return evaluate_stable_combinatorial("FallingFactorial", total_expression, chosen_expression)


def _greatest_common_divisor(*values: SymbolicValue) -> Expr:
    return Integer(math.gcd(*_integer_arguments(values)))


def _least_common_multiple(*values: SymbolicValue) -> Expr:
    return Integer(exact_least_common_multiple(_integer_arguments(values)))


def _integer_arguments(values: Sequence[SymbolicValue]) -> list[int]:
    integers: list[int] = []
    for position, expression in enumerate(require_expressions(values), 1):
        if not isinstance(expression, Integer):
            raise ValueError(
                _INTEGER_SYMBOLS_MESSAGE
                if expression.free_symbols
                else f"argument {position} must be an integer"
            )
        integers.append(int(expression))
    return integers


def _sum(*values: SymbolicValue, restrictions: list[DomainRestriction]) -> Basic:
    return reduce_symbolic_arguments(ast.Add(), values, restrictions=restrictions)


def _product(*values: SymbolicValue, restrictions: list[DomainRestriction]) -> Basic:
    return reduce_symbolic_arguments(ast.Mult(), values, restrictions=restrictions)


def _mean(*values: SymbolicValue, restrictions: list[DomainRestriction]) -> Basic:
    total = _sum(*values, restrictions=restrictions)
    return apply_symbolic_binary_operator(
        ast.Div(), total, Integer(len(values)), restrictions=restrictions
    )
