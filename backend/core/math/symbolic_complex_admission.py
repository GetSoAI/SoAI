"""SoAI - Admission for dense native complex power decompositions [backend/core/math/symbolic_complex_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import TYPE_CHECKING

from sympy import Add, Basic, Expr, Float, I, Integer, Mul, Piecewise, Pow, Rational, false, true

from core.math.errors import MathExpressionError
from core.math.exact_integers import integer_budget_error
from core.math.expression_limits import MAX_INTEGER_BITS, MAX_PROGRAM_NODES
from core.math.symbolic_complex_expansion import (
    ComplexDecompositionLimit,
    complex_power_expansion_is_bounded,
    preserved_complex_components,
    rectangular_numeric_components,
)
from core.math.symbolic_integer_budget import (
    prepare_symbolic_transformation,
    replace_symbolic_nodes,
)
from core.math.symbolic_native_admission import ensure_symbolic_value_within_budget
from core.math.symbolic_numeric_axes import numeric_complex_axis, numeric_power_axis_components
from core.math.symbolic_precision import (
    bounded_float_rational,
    bounded_float_replacements,
    evaluate_symbolic_float,
    stable_real_sum,
)
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    float_precision_bits,
    is_evaluated_symbolic_number,
    require_expression,
)

if TYPE_CHECKING:
    from core.math.symbolic_values import SymbolicValue

__all__ = (
    "admitted_complex_components",
    "bounded_numeric_components",
    "complex_numeric_constants",
    "exact_numeric_components",
    "numeric_components_for_precision",
    "prepare_complex_numeric_value",
    "prepare_numeric_expression",
)


@dataclass(slots=True)
class _ComponentBudget:
    remaining: int = MAX_PROGRAM_NODES

    def consume(self) -> None:
        self.remaining -= 1
        if self.remaining < 0:
            raise ComplexDecompositionLimit()


def admitted_complex_components(value: Expr) -> tuple[Expr, Expr]:
    if (
        isinstance(value, Mul)
        and not value.has(*UNEVALUATED_SYMBOLIC_TYPES)
        and value.is_number
        and value.has(Pow)
        and any(isinstance(factor, Float) for factor in value.args)
    ):
        return preserved_complex_components(_numeric_value(value))
    if not complex_power_expansion_is_bounded(value):
        if not value.has(Float, *UNEVALUATED_SYMBOLIC_TYPES) and value.is_number:
            parts = exact_numeric_components(value)
            if parts is not None:
                return parts
    value = require_expression(prepare_complex_numeric_value(value, exact_powers=True), position=1)
    if not complex_power_expansion_is_bounded(value):
        raise ComplexDecompositionLimit()
    value = require_expression(prepare_symbolic_transformation(value), position=1)
    return preserved_complex_components(value)


def numeric_components_for_precision(value: SymbolicValue | None) -> tuple[Expr, Expr] | None:
    if isinstance(value, Float | Rational):
        return value, Integer(0)
    if not is_evaluated_symbolic_number(value):
        return None
    try:
        if not value.has(Float) and not complex_power_expansion_is_bounded(value):
            if numeric_complex_axis(value) is not None:
                return None
            return exact_numeric_components(value)
        return admitted_complex_components(value)
    except MathExpressionError:
        return None


def exact_numeric_components(value: Expr) -> tuple[Rational, Rational] | None:
    parts = _rational_components(value, _ComponentBudget())
    return None if parts is None else (_exact_component(parts[0]), _exact_component(parts[1]))


def _numeric_value(value: Expr) -> Expr:
    precision = max(map(float_precision_bits, value.atoms(Float)))
    prepared = require_expression(prepare_numeric_expression(value), position=1)
    return evaluate_symbolic_float(prepared, precision)


def _closed_numeric_operations(value: Basic) -> tuple[Add | Pow, ...]:
    operations: list[Add | Pow] = []
    pending = [value]
    budget = _ComponentBudget()
    while pending:
        current = pending.pop()
        budget.consume()
        if is_evaluated_symbolic_number(current) and isinstance(current, Add | Pow):
            operations.append(current)
        pending.extend(_operands(current))
    return tuple(operations)


def complex_numeric_constants(value: Basic) -> tuple[Add | Pow, ...]:
    return tuple(
        operation
        for operation in _closed_numeric_operations(value)
        if isinstance(operation, Pow)
        and (operation.has(Float) or not complex_power_expansion_is_bounded(operation))
        or isinstance(operation, Add)
        and operation.has(Float)
        and rectangular_numeric_components(operation) is None
    )


def prepare_numeric_expression(value: Basic) -> Basic:
    replacements: dict[Basic, Basic] = {}
    for operation in _closed_numeric_operations(value):
        if isinstance(operation, Add):
            if operation.has(Float) and operation.has(Pow):
                sum_components = bounded_numeric_components(operation)
                if sum_components is not None:
                    replacements[operation] = sum_components[0] + I * sum_components[1]
                elif complex_power_expansion_is_bounded(operation):
                    try:
                        rationalized = replace_symbolic_nodes(
                            operation, bounded_float_replacements(operation)
                        )
                        real, imaginary = admitted_complex_components(
                            require_expression(rationalized, position=1)
                        )
                        rationalized = real + I * imaginary
                    except MathExpressionError:
                        rationalized = None
                    if rationalized is not None:
                        replacements[operation] = rationalized
            continue
        parts = numeric_power_axis_components(operation)
        if parts is not None:
            real, imaginary = parts
            replacement = real if imaginary == 0 else Mul(I, imaginary, evaluate=False)
            if replacement != operation:
                replacements[operation] = replacement
    return (
        replace_symbolic_nodes(value, replacements, numerical_evaluation=True)
        if replacements
        else value
    )


def _operands(value: Basic) -> tuple[Basic, ...]:
    if isinstance(value, UNEVALUATED_SYMBOLIC_TYPES):
        return ()
    if not isinstance(value, Piecewise):
        return value.args
    operands: list[Basic] = []
    for branch in value.args:
        if branch.cond != false:
            operands.extend((branch.cond, branch.expr))
        if branch.cond == true:
            break
    return tuple(operands)


def prepare_complex_numeric_value(value: Basic, *, exact_powers: bool = False) -> Basic:
    replacements: dict[Basic, Basic] = {}
    pending: list[Basic] = [value]
    budget = _ComponentBudget()
    while pending:
        current = pending.pop()
        budget.consume()
        if isinstance(current, UNEVALUATED_SYMBOLIC_TYPES):
            continue
        if (
            isinstance(current, Add)
            and not current.has(*UNEVALUATED_SYMBOLIC_TYPES)
            and current.is_number
            and current.has(Float)
        ):
            real, imaginary = _numeric_sum_components(current)
            replacements[current] = real + I * imaginary
            continue
        if (
            isinstance(current, Mul)
            and not current.has(*UNEVALUATED_SYMBOLIC_TYPES)
            and current.is_number
            and current.has(Pow)
            and any(isinstance(factor, Float) for factor in current.args)
        ):
            replacements[current] = _numeric_value(current)
            continue
        if (
            isinstance(current, Pow)
            and not current.has(*UNEVALUATED_SYMBOLIC_TYPES)
            and current.is_number
        ):
            if current.has(Float):
                replacements[current] = _numeric_value(current)
                continue
            if exact_powers and not complex_power_expansion_is_bounded(current):
                parts = exact_numeric_components(current)
                if parts is not None:
                    real, imaginary = parts
                    replacements[current] = real + I * imaginary
                    continue
        pending.extend(_operands(current))
    return replace_symbolic_nodes(value, replacements) if replacements else value


def bounded_numeric_components(value: Expr) -> tuple[Rational, Rational] | None:
    try:
        return exact_numeric_components(value)
    except MathExpressionError:
        return None


def _numeric_sum_components(value: Add) -> tuple[Expr, Expr]:
    pairs = [
        admitted_complex_components(require_expression(argument, position=1))
        for argument in value.args
    ]
    if not any(isinstance(constant, Pow) for constant in complex_numeric_constants(value)):
        return (
            stable_real_sum([pair[0] for pair in pairs]),
            stable_real_sum([pair[1] for pair in pairs]),
        )
    exact = bounded_numeric_components(value)
    evaluated = exact if exact is not None else preserved_complex_components(_numeric_value(value))
    parts: list[Expr] = []
    for index, component in enumerate(evaluated):
        precision = max(
            (float_precision_bits(number) for pair in pairs for number in pair[index].atoms(Float)),
            default=None,
        )
        if precision is None:
            parts.append(stable_real_sum([pair[index] for pair in pairs]))
        elif isinstance(component, Rational | Float):
            parts.append(Float(component, precision=precision))
        else:
            parts.append(component)
    return parts[0], parts[1]


def _rational_components(value: Expr, budget: _ComponentBudget) -> tuple[Fraction, Fraction] | None:
    budget.consume()
    if isinstance(value, Float):
        rational = bounded_float_rational(value)
        return (
            None if rational is None else (Fraction(int(rational.p), int(rational.q)), Fraction(0))
        )
    if isinstance(value, Rational):
        return Fraction(int(value.p), int(value.q)), Fraction(0)
    if value == I:
        return Fraction(0), Fraction(1)
    if isinstance(value, Pow) and isinstance(value.exp, Integer):
        base = _rational_components(value.base, budget)
        return None if base is None else _rational_power(base, int(value.exp))
    if not isinstance(value, Add | Mul):
        return None
    result = Fraction(0 if isinstance(value, Add) else 1), Fraction(0)
    for argument in value.args:
        if not isinstance(argument, Expr):
            return None
        parts = _rational_components(argument, budget)
        if parts is None:
            return None
        result = (
            _bounded_components(result[0] + parts[0], result[1] + parts[1])
            if isinstance(value, Add)
            else _multiply_components(result, parts)
        )
    return result


def _rational_power(
    base: tuple[Fraction, Fraction], exponent: int
) -> tuple[Fraction, Fraction] | None:
    base = _bounded_components(*base)
    real, imaginary = base
    if exponent < 0:
        norm = real * real + imaginary * imaginary
        if not norm:
            return None
        base = _bounded_components(real / norm, -imaginary / norm)
        exponent = -exponent
    if base[1] == 0 and base[0] in (-1, 0, 1):
        return base[0] ** exponent, Fraction(0)
    if base[0] == 0 and base[1] in (-1, 1):
        direction = exponent % 4
        return (
            (Fraction(1), Fraction(0)),
            (Fraction(0), base[1]),
            (Fraction(-1), Fraction(0)),
            (Fraction(0), -base[1]),
        )[direction]
    result = Fraction(1), Fraction(0)
    while exponent:
        if exponent % 2:
            result = _multiply_components(result, base)
        exponent //= 2
        if exponent:
            base = _multiply_components(base, base)
    return result


def _multiply_components(
    left: tuple[Fraction, Fraction], right: tuple[Fraction, Fraction]
) -> tuple[Fraction, Fraction]:
    real, imaginary = _bounded_components(*left)
    other_real, other_imaginary = _bounded_components(*right)
    return _bounded_components(
        real * other_real - imaginary * other_imaginary,
        real * other_imaginary + imaginary * other_real,
    )


def _bounded_components(real: Fraction, imaginary: Fraction) -> tuple[Fraction, Fraction]:
    if any(
        max(part.numerator.bit_length(), part.denominator.bit_length()) > 4 * MAX_INTEGER_BITS + 4
        for part in (real, imaginary)
    ):
        raise integer_budget_error("Complex power result is too large")
    return real, imaginary


def _exact_component(value: Fraction) -> Rational:
    component = Rational(value.numerator, value.denominator)
    ensure_symbolic_value_within_budget(component)
    return component
