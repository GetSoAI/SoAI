"""SoAI - Work admission for native complex power expansion [backend/core/math/symbolic_complex_expansion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from sympy import (
    Abs,
    Add,
    Basic,
    Dummy,
    Expr,
    Float,
    Function,
    I,
    Integer,
    Mul,
    Pow,
    Rational,
    atan2,
    cos,
    im,
    oo,
    re,
    sin,
)

from core.math.errors import MathExpressionError
from core.math.expression_limits import MAX_PROGRAM_NODES
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    require_expression,
    require_expressions,
)

__all__ = (
    "ComplexDecompositionLimit",
    "bounded_complex_norm_offset",
    "complex_power_expansion_is_bounded",
    "has_exact_unit_norm",
    "preserved_complex_components",
    "rectangular_numeric_components",
    "reduce_trigonometric_square_pairs",
)


class ComplexDecompositionLimit(MathExpressionError):
    def __init__(self) -> None:
        super().__init__(
            "Complex power expansion is too large; substitute values for its parameters or simplify the expression"
        )


def complex_power_expansion_is_bounded(value: Basic) -> bool:
    remaining = MAX_PROGRAM_NODES
    pending = [value]
    operations: list[Mul | Pow] = []
    while pending:
        current = pending.pop()
        remaining -= 1
        if remaining < 0:
            return False
        if isinstance(current, Abs | re | im):
            continue
        if isinstance(current, Mul) or (
            isinstance(current, Pow) and isinstance(current.exp, Integer)
        ):
            operations.append(current)
        pending.extend(current.args)
    product_terms: dict[Mul, tuple[int, int]] = {}
    for current in reversed(operations):
        if (
            isinstance(current, Pow)
            and isinstance(current.exp, Integer)
            and (
                current.base.has(*UNEVALUATED_SYMBOLIC_TYPES)
                or current.base.is_extended_real is not True
            )
        ):
            remaining -= abs(int(current.exp)) + 1
            if remaining < 0:
                return False
        elif isinstance(current, Mul):
            sums = 0
            terms = 1
            for factor in current.args:
                if isinstance(factor, Mul):
                    count, alternatives = product_terms[factor]
                elif isinstance(factor, Add) and (
                    factor.has(*UNEVALUATED_SYMBOLIC_TYPES)
                    or (factor.is_extended_real is not True and factor.is_imaginary is not True)
                ):
                    count, alternatives = 1, len(factor.args)
                else:
                    continue
                sums += count
                if sums > 1 and terms > (remaining + 1) // alternatives:
                    return False
                terms *= alternatives
            if sums > 1:
                remaining -= terms - 1
            product_terms[current] = sums, terms
    return True


def rectangular_numeric_components(value: Expr) -> tuple[Expr, Expr] | None:
    pending: list[Basic] = [value]
    remaining = MAX_PROGRAM_NODES
    while pending:
        current = pending.pop()
        remaining -= 1
        if remaining < 0:
            return None
        if isinstance(current, Rational | Float) or current == I:
            continue
        if not isinstance(current, Add | Mul):
            return None
        pending.extend(current.args)
    return value.as_real_imag() if complex_power_expansion_is_bounded(value) else None


def preserved_complex_components(value: Expr) -> tuple[Expr, Expr]:
    if not complex_power_expansion_is_bounded(value):
        raise ComplexDecompositionLimit()
    if isinstance(value, re | im):
        return value, Integer(0)
    masks: dict[Basic, Basic] = {}
    functions: list[Expr] = []
    pending: list[Basic] = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, Abs | re | im):
            continue
        if isinstance(current, Function) and current.is_number:
            functions.append(current)
            function_parts = current.as_real_imag()
            if any(
                component != 0 and component.is_zero is True for component in function_parts
            ) or (
                any(component == 0 for component in function_parts)
                and any(component.has(current) for component in function_parts)
                and any(
                    isinstance(argument, Expr) and argument.is_extended_real is False
                    for argument in current.args
                )
            ):
                masks[current] = Dummy("complex_component")
                continue
        pending.extend(current.args)
    if not masks:
        return value.as_real_imag()
    if isinstance(value, Add):
        finite_part, infinite_part = value.as_independent(oo, -oo, as_Add=True)
        if infinite_part in (oo, -oo, I * oo, -I * oo):
            real, imaginary = preserved_complex_components(finite_part)
            real_infinity, imaginary_infinity = infinite_part.as_real_imag()
            return real + real_infinity, imaginary + imaginary_infinity
    for function in reversed(functions):
        if function not in masks and function.has(*masks):
            masks[function] = Dummy("complex_component")
    masked = require_expression(value.xreplace(masks), position=1)
    if not complex_power_expansion_is_bounded(masked):
        raise ComplexDecompositionLimit()
    parts = masked.as_real_imag()
    bindings = {marker: original for original, marker in masks.items()}
    components: dict[Basic, Basic] = {}
    for part in parts:
        for component in part.atoms(re, im):
            original = require_expression(component.args[0].xreplace(bindings), position=1)
            if original != component.args[0]:
                components[component] = (
                    re(original, evaluate=False)
                    if isinstance(component, re)
                    else im(original, evaluate=False)
                )
    for part in parts:
        for component in part.atoms(atan2):
            arguments = tuple(
                require_expression(argument.xreplace(components).xreplace(bindings), position=1)
                for argument in component.args
            )
            if arguments != component.args:
                components[component] = atan2(arguments[0], arguments[1], evaluate=False)
    real, imaginary = (
        require_expression(part.xreplace(components).xreplace(bindings), position=1)
        for part in parts
    )
    return (
        re(value, evaluate=False) if real != 0 and real.is_zero is True else real,
        im(value, evaluate=False) if imaginary != 0 and imaginary.is_zero is True else imaginary,
    )


def bounded_complex_norm_offset(value: Expr) -> Expr:
    if has_exact_unit_norm(value):
        return Integer(0)
    if isinstance(value, Pow) and value.exp == -1 and value.base.has(sin, cos):
        real, imaginary = preserved_complex_components(value.base)
        denominator = reduce_trigonometric_square_pairs(real**2 + imaginary**2)
        if isinstance(denominator, Rational) and denominator.is_positive is True:
            return 1 / denominator - 1
    squared_norm = Abs(value) ** 2
    if isinstance(squared_norm, Pow) and squared_norm.exp == -1:
        denominator = reduce_trigonometric_square_pairs(squared_norm.base)
        if isinstance(denominator, Rational) and denominator.is_positive is True:
            return 1 / denominator - 1
    return reduce_trigonometric_square_pairs(squared_norm - 1)


def reduce_trigonometric_square_pairs(value: Expr) -> Expr:
    if not isinstance(value, Add):
        return value
    original_terms = set(value.args)
    terms: list[Expr] = []
    for element in value.args:
        term = require_expression(element, position=1)
        coefficient, factor = term.as_coeff_Mul()
        if isinstance(factor, Pow) and isinstance(factor.base, cos) and factor.exp == 2:
            phase = require_expression(factor.base.args[0], position=1)
            paired_term = coefficient * sin(phase, evaluate=False) ** 2
            if phase.is_real is True and phase.is_finite is True and paired_term in original_terms:
                terms.extend((coefficient, -paired_term))
                continue
        terms.append(term)
    return Add(*terms)


def has_exact_unit_norm(value: Expr) -> bool:
    if not complex_power_expansion_is_bounded(value):
        raise ComplexDecompositionLimit()
    completed: dict[Expr, bool] = {}
    pending: list[tuple[Expr, bool]] = [(value, False)]
    remaining = MAX_PROGRAM_NODES
    while pending:
        current, expanded = pending.pop()
        if current in completed:
            continue
        if expanded:
            completed[current] = (
                all(completed[require_expression(factor, position=1)] for factor in current.args)
                if isinstance(current, Mul)
                else completed[require_expression(current.args[0], position=1)]
            )
            continue
        remaining -= 1
        if remaining < 0:
            raise ComplexDecompositionLimit()
        if current in (1, -1, I, -I):
            completed[current] = True
            continue
        if isinstance(current, Mul):
            children = tuple(require_expressions(current.args))
        elif (
            isinstance(current, Pow)
            and current.exp.is_real is True
            and current.exp.is_finite is True
        ):
            children = (current.base,)
        else:
            completed[current] = _is_trigonometric_unit(current)
            continue
        pending.append((current, True))
        pending.extend((child, False) for child in children)
    return completed[value]


def _is_trigonometric_unit(value: Expr) -> bool:
    if not isinstance(value, Add) or len(value.args) != 2:
        return False
    parts = [_trigonometric_part(require_expression(term, position=1)) for term in value.args]
    first, second = parts
    return (
        first is not None
        and second is not None
        and first[0] == second[0]
        and first[1] != second[1]
        and first[2] != second[2]
    )


def _trigonometric_part(value: Expr) -> tuple[Expr, str, bool] | None:
    coefficient, factor = value.as_coeff_Mul()
    if coefficient not in (-1, 1):
        return None
    imaginary = False
    if isinstance(factor, Mul) and len(factor.args) == 2 and I in factor.args:
        factor = require_expression(next(part for part in factor.args if part != I), position=1)
        imaginary = True
    if not isinstance(factor, sin | cos):
        return None
    phase = require_expression(factor.args[0], position=1)
    if phase.is_real is not True or phase.is_finite is not True:
        return None
    return phase, "sin" if isinstance(factor, sin) else "cos", imaginary
