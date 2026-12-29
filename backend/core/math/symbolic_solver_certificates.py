"""SoAI - Stored coefficient certificates and scoped solver provenance [backend/core/math/symbolic_solver_certificates.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from sympy import (
    Add,
    Dict,
    Equality,
    Expr,
    Float,
    ImmutableMatrix,
    Pow,
    Rational,
    S,
    cancel,
    fraction,
    nan,
    nfloat,
    sstr,
    together,
    zoo,
)
from sympy.logic.boolalg import Boolean

from core.math.errors import MathExpressionError
from core.math.exact_integers import exact_decimal_ratio
from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_complex_admission import complex_numeric_constants
from core.math.symbolic_complex_expansion import ComplexDecompositionLimit
from core.math.symbolic_condition_sets import equation_residual
from core.math.symbolic_factors import remove_common_float_scale
from core.math.symbolic_integer_budget import (
    prepare_symbolic_transformation,
    replace_symbolic_nodes,
)
from core.math.symbolic_matrix_algebra import certified_matrix_value
from core.math.symbolic_polynomial_coefficients import (
    has_variable_power,
    normalize_exponential_equation,
    sparse_polynomial_coefficients,
)
from core.math.symbolic_polynomial_components import compact_linear_point
from core.math.symbolic_precision import bounded_float_replacements, evaluate_symbolic_float
from core.math.symbolic_precision_evidence import carry_symbolic_precision, infer_symbolic_precision
from core.math.symbolic_text import format_symbolic_text
from core.math.symbolic_values import (
    SymbolicOutcome,
    SymbolicPrecisionEvidence,
    equation_dependencies,
    float_precision_bits,
    require_expression,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Basic, Symbol

    from core.math.symbolic_values import DomainRestriction, Substitution

__all__ = (
    "as_expression",
    "certified_scalar_problem",
    "coefficient_certificate_numbers",
    "combined_point_precision",
    "is_polynomial_in",
    "is_equation_identity",
    "rounded_scalar_roots",
    "rounded_system_points",
    "solution_numbers",
    "specialize_equations",
    "substitute_target",
)


def coefficient_certificate_numbers(
    targets: Sequence[Expr | Boolean], point: dict[Symbol, Expr]
) -> set[Float]:
    numbers: set[Float] = set()
    for target in targets:
        expression = as_expression(target)
        retained: set[Basic] = set()
        transform_deferred(
            expression,
            lambda masked: cancel(
                require_expression(substitute_symbols(masked, point, simultaneous=True), position=1)
            ),
            opaque_values=(*complex_numeric_constants(expression), *expression.atoms(Float)),
            retained_constants=retained,
        )
        numbers.update(number for constant in retained for number in constant.atoms(Float))
    return numbers


def specialize_equations(
    targets: Sequence[Expr | Boolean],
    source_targets: Sequence[Expr | Boolean],
    values: dict[Symbol, Expr],
) -> tuple[list[Expr | Boolean], list[Expr | Boolean]]:
    specialized: list[Expr | Boolean] = []
    sources: list[Expr | Boolean] = []
    certified_values: dict[Symbol, Expr] | None = None
    for target, source in zip(targets, source_targets, strict=True):
        expression = as_expression(target)
        original = require_expression(substitute_target(as_expression(source), values), position=1)
        sources.append(original)
        if (
            expression == as_expression(source)
            and not complex_numeric_constants(expression)
            and not (expression.has(Float) and expression.is_rational_function(*values))
        ):
            specialized.append(substitute_target(expression, values))
            continue
        if certified_values is None:
            points = certified_matrix_value(
                ImmutableMatrix(list(values.values())), exact_floats=True
            )
            certified_values = dict(zip(values, points, strict=True))
        certificate = certified_matrix_value(ImmutableMatrix([expression]), exact_floats=True)[0]
        intended = require_expression(substitute_target(certificate, certified_values), position=1)
        if original.has(zoo, nan):
            specialized.append(intended)
            continue
        observed = certified_matrix_value(ImmutableMatrix([original]), exact_floats=True)[0]
        specialized.append(original if cancel(observed - intended) == 0 else intended)
    return specialized, sources


def as_expression(target: Expr | Boolean) -> Expr:
    if isinstance(target, Equality):
        residual = equation_residual(target)
        if residual is None:
            raise ValueError(
                "an equation with nonfinite operands must retain its original relation"
            )
        return residual
    if isinstance(target, Expr):
        return target
    raise ValueError("argument 1 must be an equation such as x**2 == 4 or an expression")


def substitute_target(target: Expr | Boolean, values: Substitution) -> Expr | Boolean:
    result = substitute_symbols(target, values)
    if isinstance(result, Expr | Boolean):
        return result
    raise ValueError("substituting a parameter value produced an unsupported value")


def is_equation_identity(target: Expr | Boolean) -> bool:
    if target == S.true:
        return True
    if not isinstance(target, Expr | Equality):
        return False
    residual = as_expression(target)
    if residual.is_zero is True:
        return True
    if not isinstance(residual, Add) or residual.has(Float) or not residual.free_symbols:
        return False
    if not any(power.exp.is_negative for power in residual.atoms(Pow)):
        return False
    if not residual.is_rational_function(*residual.free_symbols):
        return False
    numerator, _denominator = residual.as_numer_denom()
    try:
        return not sparse_polynomial_coefficients(numerator, min(residual.free_symbols, key=str))
    except (ValueError, MathExpressionError):
        return False


def is_polynomial_in(target: Expr | Boolean, unknowns: Sequence[Symbol]) -> bool:
    prepared = require_expression(
        prepare_symbolic_transformation(as_expression(target)), position=1
    )
    numerator, _denominator = fraction(together(prepared))
    return numerator.is_polynomial(*unknowns)


def _certified_scalar_equation(source: Expr, symbol: Symbol, *, restricted: bool) -> Expr:
    if source.has(Float) and (
        source.is_rational_function(symbol) or has_variable_power(source, symbol)
    ):
        try:
            return certified_matrix_value(ImmutableMatrix([source]), exact_floats=True)[0]
        except ComplexDecompositionLimit:
            reduced = remove_common_float_scale(source)
            if reduced != source:
                return _certified_scalar_equation(reduced, symbol, restricted=restricted)
            if not restricted:
                affine = compact_linear_point(ImmutableMatrix([source]), [symbol])
                if affine is not None:
                    return symbol - affine[symbol]
            raise
    return source


def certified_scalar_problem(
    source: Expr, symbol: Symbol, restrictions: Sequence[DomainRestriction]
) -> tuple[Expr, list[DomainRestriction]]:
    expression = normalize_exponential_equation(
        _certified_scalar_equation(source, symbol, restricted=bool(restrictions)), symbol
    )
    certified: list[DomainRestriction] = []
    for restriction in restrictions:
        try:
            zero = _certified_scalar_equation(restriction.zero, symbol, restricted=True)
        except ComplexDecompositionLimit:
            certified.append(restriction)
        else:
            certified.append(
                replace(restriction, zero=normalize_exponential_equation(zero, symbol))
            )
    return expression, certified


def _rounded_solution_value(
    value: Expr, precision: int, *, native: bool, preserve_rational: bool = True
) -> Expr:
    if native:
        rounded = nfloat(value, exponent=False)
    elif value.is_number:
        rounded = evaluate_symbolic_float(value, precision)
    else:
        return value
    if (value.free_symbols or preserve_rational and isinstance(value, Rational)) and rounded.has(
        Float
    ):
        certified = replace_symbolic_nodes(rounded, bounded_float_replacements(rounded))
        if certified != value:
            return value
        if isinstance(value, Rational) and isinstance(rounded, Float):
            try:
                displayed = exact_decimal_ratio(format_symbolic_text(rounded))
            except MathExpressionError:
                return value
            if displayed != (value.p, value.q):
                return value
    return rounded


def rounded_scalar_roots(
    outcome: SymbolicOutcome, source: Expr, symbol: Symbol, *, restricted: bool
) -> SymbolicOutcome:
    if not outcome.items or any(not isinstance(item, Expr) for item in outcome.items):
        return replace(
            outcome, approximate_numbers=(*outcome.approximate_numbers, *source.atoms(Float))
        )
    exact = tuple(item for item in outcome.items if isinstance(item, Expr))
    preserve_roots = (
        restricted or not source.is_polynomial(symbol) or any(outcome.item_restrictions)
    )
    precisions = [
        min(
            map(float_precision_bits, coefficient_certificate_numbers([source], {symbol: item})),
            default=None,
        )
        for item in exact
    ]
    items = tuple(
        (
            _rounded_solution_value(item, bits, native=False, preserve_rational=len(exact) > 1)
            if bits is not None and not preserve_roots
            else item
        )
        for item, bits in zip(exact, precisions, strict=True)
    )
    if len({format_symbolic_text(item) for item in items}) != len(exact):
        items = exact
    precision = tuple(
        carry_symbolic_precision(item, [SymbolicPrecisionEvidence(bits=bits)])
        for item, bits in zip(items, precisions, strict=True)
    )
    return replace(
        outcome, items=items, text=format_symbolic_text(list(items)), item_precision=precision
    )


def rounded_system_points(
    points: list[dict[Symbol, Expr]],
    original: ImmutableMatrix,
    unknowns: Sequence[Symbol],
    *,
    restricted: bool,
) -> tuple[list[dict[Symbol, Expr]], tuple[SymbolicPrecisionEvidence, ...]]:
    dependencies = equation_dependencies(list(original), set(unknowns))
    native: dict[Symbol, bool] = {}
    precisions: dict[Symbol, int] = {}
    for symbol, indices in dependencies.items():
        sources = [original[index] for index in indices]
        bits = [
            float_precision_bits(number) for source in sources for number in source.atoms(Float)
        ]
        if bits:
            native[symbol] = any(complex_numeric_constants(source) for source in sources)
            precisions[symbol] = float_precision_bits(Float(0)) if native[symbol] else min(bits)
    preserve_roots = restricted or any(not source.is_polynomial(*unknowns) for source in original)
    rounded = (
        points
        if preserve_roots
        else [
            {
                symbol: (
                    _rounded_solution_value(value, precisions[symbol], native=native[symbol])
                    if symbol in precisions
                    else value
                )
                for symbol, value in point.items()
            }
            for point in points
        ]
    )
    if len({format_symbolic_text(Dict(point)) for point in rounded}) != len(points):
        rounded = points
    return rounded, tuple(
        SymbolicPrecisionEvidence(
            parts=tuple(
                carry_symbolic_precision(
                    value, [SymbolicPrecisionEvidence(bits=precisions.get(symbol))]
                )
                for symbol, value in sorted(point.items(), key=lambda pair: sstr(pair[0]))
            )
        )
        for point in rounded
    )


def combined_point_precision(
    parts: dict[Symbol, SymbolicOutcome], point: Dict
) -> SymbolicPrecisionEvidence:
    return SymbolicPrecisionEvidence(
        parts=tuple(
            infer_symbolic_precision(parts[symbol]).parts[parts[symbol].items.index(value)]
            for symbol, value in sorted(point.items(), key=lambda pair: sstr(pair[0]))
        )
    )


def solution_numbers(outcome: SymbolicOutcome) -> set[Float]:
    return {Float(0, precision=bits) for bits in infer_symbolic_precision(outcome).precisions()}
