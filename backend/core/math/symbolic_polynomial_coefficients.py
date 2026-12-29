"""SoAI - Bounded sparse coefficients for local polynomial certificates [backend/core/math/symbolic_polynomial_coefficients.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from sympy import Add, Expr, Float, Integer, Mul, Pow, Symbol, exp, log

from core.math.expression_limits import MAX_PROGRAM_NODES
from core.math.symbolic_integer_budget import rebuild_symbolic_operation
from core.math.symbolic_native_admission import ensure_symbolic_value_within_budget
from core.math.symbolic_values import require_expression, require_expressions

__all__ = (
    "affine_coefficients",
    "has_variable_power",
    "normalize_exponential_equation",
    "real_exponential_coefficients",
    "sparse_polynomial_coefficients",
)

_COMPLEXITY_MESSAGE = "Polynomial coefficient expansion is too complex"


@dataclass(slots=True)
class _ExpansionBudget:
    remaining: int

    def consume(self, count: int) -> None:
        if count > self.remaining:
            raise ValueError(_COMPLEXITY_MESSAGE)
        self.remaining -= count


def sparse_polynomial_coefficients(value: Expr, symbol: Symbol) -> dict[int, Expr]:
    expanded = _expand(value, _ExpansionBudget(MAX_PROGRAM_NODES))
    coefficients: dict[int, Expr] = {}
    for term in _terms(expanded):
        if term.is_zero is True:
            continue
        coefficient, coordinate = term.as_independent(symbol, as_Add=False)
        degree = _coordinate_degree(coordinate, symbol)
        combined = _checked(coefficients.get(degree, Integer(0)) + coefficient)
        if combined.is_zero is True:
            coefficients.pop(degree, None)
        else:
            coefficients[degree] = combined
    return coefficients


def affine_coefficients(value: Expr, symbol: Symbol) -> tuple[Expr, Expr] | None:
    try:
        coefficients = sparse_polynomial_coefficients(value, symbol)
    except ValueError:
        return None
    if set(coefficients) - {0, 1}:
        return None
    return coefficients.get(0, Integer(0)), coefficients.get(1, Integer(0))


def real_exponential_coefficients(value: Expr, symbol: Symbol) -> tuple[Expr, Expr] | None:
    if not isinstance(value, exp) or value.free_symbols != {symbol} or value.has(Float):
        return None
    coefficients = affine_coefficients(require_expression(value.args[0], position=1), symbol)
    if coefficients is None or not all(
        part.is_real is True and part.is_finite is True for part in coefficients
    ):
        return None
    return coefficients


def has_variable_power(value: Expr, symbol: Symbol) -> bool:
    return any(symbol in power.exp.free_symbols for power in value.atoms(Pow))


def normalize_exponential_equation(value: Expr, symbol: Symbol) -> Expr:
    if isinstance(value, Mul):
        factors = tuple(require_expressions(value.args))
        normalized = tuple(normalize_exponential_equation(part, symbol) for part in factors)
        return value if normalized == factors else Mul(*normalized)
    if isinstance(value, Pow) and isinstance(value.exp, Integer):
        base = normalize_exponential_equation(value.base, symbol)
        return value if base == value.base else _power(base, value.exp)
    if not isinstance(value, Add) or len(value.args) != 2 or value.free_symbols != {symbol}:
        return value
    terms: list[tuple[Expr, Expr]] = []
    for term in require_expressions(value.args):
        scale, factor = term.as_independent(symbol, as_Add=False)
        if scale.is_finite is not True or scale.is_zero is not False:
            return value
        if (
            isinstance(factor, Pow)
            and not factor.base.free_symbols
            and factor.base.is_finite is True
            and factor.base.is_zero is False
        ):
            exponent = factor.exp * log(factor.base)
        elif isinstance(factor, exp):
            exponent = require_expression(factor.args[0], position=1)
        elif factor == 1:
            exponent = Integer(0)
        else:
            return value
        if exponent.has(Float) or exponent.is_polynomial(symbol) is not True:
            return value
        terms.append((scale, exponent))
    left, first = terms[0]
    right, second = terms[1]
    if first == 0:
        left, first, right, second = right, second, left, first
    if second == 0 and value.has(exp) and not has_variable_power(value, symbol):
        return value
    coefficients = sparse_polynomial_coefficients(first - second, symbol)
    if any(coefficient.is_finite is not True for coefficient in coefficients.values()):
        return value
    exponent = Add(*(coefficient * symbol**degree for degree, coefficient in coefficients.items()))
    return exp(exponent) + right / left


def _coordinate_degree(value: Expr, symbol: Symbol) -> int:
    if value == 1:
        return 0
    if value == symbol:
        return 1
    if isinstance(value, Pow) and value.base == symbol and isinstance(value.exp, Integer):
        if value.exp >= 0:
            return int(value.exp)
    raise ValueError("The expression is not a polynomial in the coordinate")


def _expand(value: Expr, budget: _ExpansionBudget) -> Expr:
    if isinstance(value, Add):
        budget.consume(len(value.args))
        return _checked(
            Add(*(_expand(require_expression(part, position=1), budget) for part in value.args))
        )
    if isinstance(value, Mul):
        result: Expr = Integer(1)
        for part in value.args:
            result = _multiply(
                result, _expand(require_expression(part, position=1), budget), budget
            )
        return result
    if isinstance(value, Pow) and isinstance(value.exp, Integer) and value.exp >= 0:
        base = _expand(value.base, budget)
        if not isinstance(base, Add):
            return _power(base, value.exp)
        exponent = int(value.exp)
        result = Integer(1)
        while exponent:
            if exponent % 2:
                result = _multiply(result, base, budget)
            exponent //= 2
            if exponent:
                base = _multiply(base, base, budget)
        return result
    return value


def _multiply(left: Expr, right: Expr, budget: _ExpansionBudget) -> Expr:
    left_terms, right_terms = _terms(left), _terms(right)
    budget.consume(len(left_terms) * len(right_terms))
    return _checked(
        Add(*(_checked(first * second) for first in left_terms for second in right_terms))
    )


def _power(base: Expr, exponent: Integer) -> Expr:
    return require_expression(
        rebuild_symbolic_operation(Pow(base, exponent, evaluate=False), (base, exponent)),
        position=1,
    )


def _terms(value: Expr) -> tuple[Expr, ...]:
    return (
        tuple(require_expression(part, position=1) for part in value.args)
        if isinstance(value, Add)
        else (value,)
    )


def _checked(value: Expr) -> Expr:
    ensure_symbolic_value_within_budget(value)
    return value
