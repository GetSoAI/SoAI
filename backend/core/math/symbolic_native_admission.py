"""SoAI - Admission before symbolic native function expansion [backend/core/math/symbolic_native_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import Add, Expr, Float, Integer, Mod, Mul, Rational, binomial, ff, log, nan, oo

from core.math.errors import MathExpressionError
from core.math.exact_integers import (
    ensure_binomial_within_budget,
    ensure_factorial_within_budget,
    ensure_integer_within_budget,
    ensure_permutation_within_budget,
    exact_integer_power,
)
from core.math.expression_limits import MAX_INTEGER_BITS, MAX_RESULT_TEXT_CHARS
from core.math.symbolic_power_admission import ensure_symbolic_power_within_budget
from core.math.symbolic_values import SymbolicOutcome, float_precision_bits, require_expression

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from core.math.symbolic_values import SymbolicValue

__all__ = (
    "ensure_symbolic_function_within_budget",
    "evaluate_symbolic_combinatorial",
    "ensure_symbolic_value_within_budget",
)


def ensure_symbolic_function_within_budget(name: str, arguments: Sequence[Expr]) -> None:
    argument = arguments[0]
    if name == "gamma":
        if isinstance(argument, Integer) and argument > 0:
            ensure_factorial_within_budget(int(argument) - 1)
        elif isinstance(argument, Rational) and argument.q == 2:
            numerator = int(argument.p)
            count = max(numerator // 2 - 1, 0) if numerator > 0 else (1 - numerator) // 2
            ensure_factorial_within_budget(count)
    elif name == "factorial" and isinstance(argument, Integer) and argument >= 0:
        ensure_factorial_within_budget(int(argument))
    elif name == "exp":
        _ensure_exponential_powers(argument, Integer(1))
    elif name == "harmonic":
        _ensure_harmonic_within_budget(arguments)
    elif name in ("binomial", "FallingFactorial") and len(arguments) == 2:
        chosen = arguments[1]
        if (
            isinstance(argument, Integer)
            and isinstance(chosen, Integer)
            and min(argument, chosen) >= 0
        ):
            if name == "binomial":
                ensure_binomial_within_budget(int(argument), int(chosen))
            else:
                ensure_permutation_within_budget(int(argument), int(chosen))
        elif isinstance(chosen, Integer):
            if chosen > 0 and isinstance(argument, Rational):
                exact_integer_power(int(argument.q), int(chosen))
            if abs(chosen) > MAX_RESULT_TEXT_CHARS:
                raise MathExpressionError(
                    "Combinatorial expansion is too complex; substitute concrete integer counts or use a smaller count"
                )
        elif name == "binomial" and chosen.is_number:
            for shifted in (argument + 1, chosen + 1, argument - chosen + 1):
                ensure_symbolic_function_within_budget("gamma", (shifted,))


def _ensure_harmonic_within_budget(arguments: Sequence[Expr]) -> None:
    argument = arguments[0]
    order = arguments[1] if len(arguments) > 1 else Integer(1)
    if order == 0 or argument in (0, 1):
        return
    if isinstance(order, Integer) and order < 0:
        ensure_symbolic_power_within_budget(argument, -order)
        amount = abs(int(order))
    elif isinstance(argument, Integer) and argument >= 0:
        if isinstance(order, Integer):
            ensure_symbolic_power_within_budget(argument, order)
        amount = int(argument)
    else:
        return
    if amount > MAX_RESULT_TEXT_CHARS:
        raise MathExpressionError(
            "Harmonic expansion is too complex; use a smaller finite range or order"
        )


def _ensure_exponential_powers(argument: Expr, coefficient: Expr) -> None:
    if isinstance(argument, log):
        ensure_symbolic_power_within_budget(argument.args[0], coefficient)
    elif isinstance(argument, Add):
        for term in argument.args:
            _ensure_exponential_powers(require_expression(term, position=1), coefficient)
    elif isinstance(argument, Mul):
        for index, factor in enumerate(argument.args):
            if isinstance(factor, Add | log):
                scale = coefficient * Mul(
                    *(
                        require_expression(term, position=1)
                        for offset, term in enumerate(argument.args)
                        if offset != index
                    )
                )
                _ensure_exponential_powers(factor, scale)


def evaluate_symbolic_combinatorial(
    name: str,
    total: Expr,
    chosen: Expr,
    *,
    prepare: Callable[[str, Expr, Expr], Expr | None] | None = None,
) -> Expr:
    if chosen.is_zero is True:
        return Integer(1)
    if name == "FallingFactorial" and total in (nan, oo, -oo) and isinstance(chosen, Integer):
        return ff(total, chosen)
    if name == "binomial" and chosen.is_integer is True and chosen.is_negative is True:
        return Integer(0)
    if (
        name == "binomial"
        and total.is_finite is True
        and (total.is_nonnegative is True or total.is_integer is False)
        and (total - chosen).is_zero is True
    ):
        return Integer(1)
    if name == "binomial" and (
        (chosen - 1).is_zero is True
        or (
            (total.is_nonnegative is True or total.is_integer is False)
            and (total - chosen - 1).is_zero is True
        )
    ):
        return total
    if (
        total.is_nonnegative is True
        and chosen.is_positive is True
        and Mod(total, 1).is_zero is True
        and Mod(chosen, 1).is_zero is True
        and chosen > total
    ):
        return Integer(0)
    counts = (total, chosen)
    normalized = tuple(
        (
            Integer(int(value))
            if isinstance(value, Float)
            and abs(value) < 2**MAX_INTEGER_BITS
            and Mod(value, 1).is_zero is True
            else value
        )
        for value in counts
    )
    ensure_symbolic_function_within_budget(name, normalized)
    prepared = None if prepare is None else prepare(name, normalized[0], normalized[1])
    result = (
        (binomial(*normalized) if name == "binomial" else ff(*normalized))
        if prepared is None
        else prepared
    )
    ensure_symbolic_value_within_budget(result)
    precisions = [
        float_precision_bits(value)
        for value, count in zip(counts, normalized, strict=True)
        if isinstance(value, Float) and isinstance(count, Integer)
    ]
    if precisions and isinstance(result, Integer) and result not in (0, 1):
        return Float(result, precision=min(precisions))
    return result


def ensure_symbolic_value_within_budget(value: SymbolicValue) -> None:
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, list):
            pending.extend(current)
        elif isinstance(current, SymbolicOutcome):
            pending.extend(current.items)
            pending.extend(case for _condition, case in current.cases)
        else:
            for number in current.atoms(Rational):
                denominator = ensure_integer_within_budget(int(number.q))
                ensure_integer_within_budget(abs(int(number.p)) // denominator)
