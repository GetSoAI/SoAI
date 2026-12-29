"""SoAI - Native polynomial expansion admission under existing output and memory limits [backend/core/math/symbolic_expansion_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
import sys
from collections.abc import Sequence
from fractions import Fraction
from heapq import heappop, heappush

from sympy import (
    Add,
    Basic,
    Dummy,
    Expr,
    I,
    Integer,
    Mul,
    Number,
    Poly,
    Pow,
    Rational,
    Symbol,
    factor_terms,
    preorder_traversal,
)
from sympy.core.exprtools import decompose_power

from core.math.errors import MathExpressionError
from core.math.exact_integers import (
    ensure_binomial_within_budget,
    ensure_integer_within_budget,
    exact_integer_power,
    exact_least_common_multiple,
)
from core.math.expression_limits import MAX_RESULT_TEXT_CHARS, SYMBOLIC_MEMORY_LIMIT_BYTES
from core.math.symbolic_integer_budget import replace_symbolic_nodes
from core.math.symbolic_polynomial_coefficients import sparse_polynomial_coefficients
from core.math.symbolic_power_admission import ensure_symbolic_power_within_budget
from core.math.symbolic_values import UNEVALUATED_SYMBOLIC_TYPES, require_expression

__all__ = (
    "admit_dense_polynomial",
    "admit_partial_fraction",
    "admit_symbolic_expansion",
    "admitted_polynomial",
    "rational_content",
)

_EXPANSION_MESSAGE = "Polynomial expansion exceeds the result or worker memory limit; keep its powers compact or expand a smaller expression"


def admit_partial_fraction(value: Expr, symbol: Symbol | None) -> bool:
    if symbol is not None:
        coefficient, exponent = value.as_coeff_exponent(symbol)
        if isinstance(exponent, Integer) and symbol not in coefficient.free_symbols:
            return True
    admit_dense_polynomial(value, *((symbol,) if symbol is not None else ()))
    return False


def admitted_polynomial(value: Expr, *symbols: Symbol) -> Poly:
    admit_dense_polynomial(value, *symbols)
    return Poly(value, *symbols)


def admit_dense_polynomial(value: Expr, *symbols: Symbol) -> None:
    reference_bytes = sys.getsizeof([None]) - sys.getsizeof([])
    maximum_degree = (SYMBOLIC_MEMORY_LIMIT_BYTES - sys.getsizeof([])) // reference_bytes - 1
    for part in value.as_numer_denom():
        polynomial = part if symbols else _inferred_polynomial(part)
        for coordinate in symbols or tuple(polynomial.free_symbols):
            degree = _polynomial_degree(polynomial, coordinate)
            if degree is None or degree <= maximum_degree:
                continue
            coefficients = sparse_polynomial_coefficients(polynomial, coordinate)
            if max(coefficients, default=0) > maximum_degree:
                raise MathExpressionError(_EXPANSION_MESSAGE)


def _inferred_polynomial(value: Expr) -> Expr:
    generators: dict[Expr, Symbol] = {}
    replacements: dict[Basic, Basic] = {}
    for current in preorder_traversal(value):
        if not isinstance(current, Expr) or isinstance(current, Add | Mul | Number) or current == I:
            continue
        if isinstance(current, Pow) and isinstance(current.exp, Integer) and current.exp >= 0:
            continue
        base, exponent = decompose_power(current)
        if exponent < 0:
            ensure_symbolic_power_within_budget(base, Integer(-1))
            base, exponent = Pow(base, Integer(-1)), -exponent
        marker = generators.get(base)
        if marker is None:
            marker = Dummy("polynomial_generator")
            generators[base] = marker
        replacements[current] = Pow(marker, Integer(exponent), evaluate=False)
    return require_expression(replace_symbolic_nodes(value, replacements), position=1)


def _polynomial_degree(value: Expr, symbol: Expr) -> int | None:
    if not value.has(symbol):
        return 0
    if value == symbol:
        return 1
    if isinstance(value, Pow) and isinstance(value.exp, Integer) and value.exp >= 0:
        degree = _polynomial_degree(value.base, symbol)
        return None if degree is None else degree * int(value.exp)
    if not isinstance(value, Add | Mul):
        return None
    degrees = [
        _polynomial_degree(require_expression(part, position=1), symbol) for part in value.args
    ]
    if any(degree is None for degree in degrees):
        return None
    integers = [degree for degree in degrees if degree is not None]
    return max(integers, default=0) if isinstance(value, Add) else sum(integers)


def admit_symbolic_expansion(value: Basic, *, factoring: bool = False) -> None:
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, UNEVALUATED_SYMBOLIC_TYPES):
            continue
        if factoring:
            if isinstance(current, Add):
                for power in current.atoms(Pow):
                    _admit_factored_power(power)
                extracted = factor_terms(current)
                if isinstance(extracted, Add):
                    admit_symbolic_expansion(extracted)
                    admit_partial_fraction(extracted, None)
                else:
                    pending.append(extracted)
            elif isinstance(current, Pow):
                _admit_factored_power(current)
                pending.append(current.base)
            elif isinstance(current, Mul) or not isinstance(current, Expr):
                pending.extend(current.args)
            continue
        if isinstance(current, Pow) and isinstance(current.base, Add):
            _admit_expanded_power(current)
        pending.extend(current.args)


def _admit_expanded_power(value: Pow) -> None:
    if not isinstance(value.exp, Rational):
        return
    exponent = abs(int(value.exp.p)) // int(value.exp.q)
    if exponent < 2:
        return
    ensure_binomial_within_budget(exponent, exponent // 2)
    ensure_integer_within_budget(math.comb(exponent, exponent // 2))
    terms = tuple(require_expression(term, position=1) for term in value.base.args)
    for term in terms:
        ensure_symbolic_power_within_budget(term, Integer(exponent))
    key_bytes = sys.getsizeof(tuple(0 for _term in terms))
    limit = SYMBOLIC_MEMORY_LIMIT_BYTES // key_bytes
    if _independent_monomials(terms):
        limit = min(limit, (MAX_RESULT_TEXT_CHARS + 1) // 2)
    choices = min(exponent, len(terms) - 1)
    total = exponent + len(terms) - 1
    count = 1
    for chosen in range(1, choices + 1):
        count = count * (total - choices + chosen) // chosen
        if count > limit:
            raise MathExpressionError(_EXPANSION_MESSAGE)
    _admit_coefficient_products(terms, exponent)


def _admit_coefficient_products(terms: tuple[Expr, ...], exponent: int) -> None:
    coefficients = [term.as_coeff_Mul(rational=True)[0] for term in terms]
    if not all(isinstance(coefficient, Rational) for coefficient in coefficients):
        return
    rationals = [coefficient for coefficient in coefficients if isinstance(coefficient, Rational)]
    try:
        _admit_maximum_integer_coefficient([abs(int(value.p)) for value in rationals], exponent)
    except MathExpressionError:
        if all(value.q == 1 for value in rationals):
            raise
        _admit_maximum_integer_coefficient([1] * len(rationals), exponent)
        _admit_rational_coefficients(
            [Fraction(abs(int(value.p)), int(value.q)) for value in rationals if value != 0],
            exponent,
        )


def _admit_maximum_integer_coefficient(coefficients: list[int], exponent: int) -> None:
    try:
        exact_integer_power(sum(coefficients), exponent)
    except MathExpressionError:
        counts = _maximum_coefficient_counts(coefficients, exponent)
    else:
        return
    remaining = exponent
    product = 1
    for coefficient, count in zip(coefficients, counts, strict=True):
        product = ensure_integer_within_budget(product * math.comb(remaining, count))
        product = ensure_integer_within_budget(product * exact_integer_power(coefficient, count))
        remaining -= count


def _admit_rational_coefficients(coefficients: list[Fraction], exponent: int) -> None:
    if len(coefficients) < 2:
        return
    coefficients = sorted(coefficients)
    counts = _maximum_coefficient_counts([value.numerator for value in coefficients], exponent)
    remaining = exponent
    selected_coefficient = Fraction(1)
    for value, count in zip(coefficients, counts, strict=True):
        selected_coefficient *= math.comb(remaining, count) * value**count
        remaining -= count
    ensure_integer_within_budget(selected_coefficient.numerator)
    ensure_integer_within_budget(selected_coefficient.denominator)
    initial = coefficients[-1] ** exponent
    ensure_integer_within_budget(initial.numerator)
    ensure_integer_within_budget(initial.denominator)
    pending = [(0, exponent, 0, initial)]
    while pending:
        index, remaining, selected, coefficient = pending.pop()
        if selected < remaining:
            following = (
                coefficient
                * Fraction(remaining - selected, selected + 1)
                * coefficients[index]
                / coefficients[-1]
            )
            ensure_integer_within_budget(following.numerator)
            ensure_integer_within_budget(following.denominator)
            pending.append((index, remaining, selected + 1, following))
        if index + 2 < len(coefficients):
            pending.append((index + 1, remaining - selected, 0, coefficient))


def _maximum_coefficient_counts(coefficients: list[int], exponent: int) -> list[int]:
    counts = [0] * len(coefficients)
    choices = [(Fraction(-coefficient), index) for index, coefficient in enumerate(coefficients)]
    choices.sort()
    for _step in range(exponent):
        _ratio, index = heappop(choices)
        counts[index] += 1
        heappush(choices, (Fraction(-coefficients[index], counts[index] + 1), index))
    return counts


def _independent_monomials(terms: tuple[Expr, ...]) -> bool:
    symbols: set[Symbol] = set()
    constant = False
    for term in terms:
        coefficient, monomial = term.as_coeff_Mul(rational=True)
        if not isinstance(coefficient, Rational):
            return False
        if monomial == 1:
            if constant:
                return False
            constant = True
            continue
        if isinstance(monomial, Symbol):
            symbol = monomial
        elif (
            isinstance(monomial, Pow)
            and isinstance(monomial.base, Symbol)
            and isinstance(monomial.exp, Integer)
            and monomial.exp != 0
        ):
            symbol = monomial.base
        else:
            return False
        if symbol in symbols:
            return False
        symbols.add(symbol)
    return True


def _admit_factored_power(value: Pow) -> None:
    ensure_symbolic_power_within_budget(value.base, value.exp)
    if not isinstance(value.base, Add):
        return
    coefficients = [
        require_expression(term, position=1).as_coeff_Mul(rational=True)[0]
        for term in value.base.args
    ]
    if not all(isinstance(coefficient, Rational) for coefficient in coefficients):
        return
    rationals = [coefficient for coefficient in coefficients if isinstance(coefficient, Rational)]
    ensure_symbolic_power_within_budget(rational_content(rationals), value.exp)


def rational_content(rationals: Sequence[Rational]) -> Rational:
    numerator = math.gcd(*(int(coefficient.p) for coefficient in rationals))
    denominator = exact_least_common_multiple(int(coefficient.q) for coefficient in rationals)
    return Rational(numerator, denominator)
