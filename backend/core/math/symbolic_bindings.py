"""SoAI - Lexical coordinates for symbolic substitution [backend/core/math/symbolic_bindings.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from sympy import (
    Add,
    Basic,
    Derivative,
    Dummy,
    Expr,
    Float,
    Function,
    I,
    Integral,
    Limit,
    Mod,
    Mul,
    Pow,
    Product,
    Rel,
    Subs,
    Sum,
    Symbol,
    Tuple,
    default_sort_key,
    floor,
    oo,
)

from core.math.expression_limits import DISPLAY_SIGNIFICANT_DIGITS
from core.math.symbolic_complex_admission import bounded_numeric_components
from core.math.symbolic_composition_staging import substitute_with_composition_masks
from core.math.symbolic_indexed_bounds import nonfinite_indexed_value
from core.math.symbolic_integer_budget import (
    rebuild_symbolic_operation,
    replace_symbolic_nodes,
)
from core.math.symbolic_precision import evaluate_symbolic_precision
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    require_expression,
    require_expressions,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

    from core.math.symbolic_values import Substitution

__all__ = (
    "combine_deferred",
    "complete_deferred",
    "compose_symbol_substitutions",
    "prepare_substitution",
    "substitute_operation_operands",
    "substitute_symbols",
    "transform_deferred",
)


def combine_deferred(values: Sequence[Expr], function: Callable[[tuple[Expr, ...]], Expr]) -> Expr:
    return require_expression(
        transform_deferred(
            Tuple(*values),
            lambda masked: function(tuple(require_expressions(masked.args))),
        ),
        position=1,
    )


def complete_deferred(value: Basic, completed: Mapping[Basic, Basic]) -> Basic:
    return transform_deferred(
        value,
        lambda masked: masked,
        pending_function=lambda pending: _replace_pending(pending, completed),
    )


def _replace_pending(value: Basic, completed: Mapping[Basic, Basic]) -> Basic:
    if value in completed:
        return completed[value]
    arguments = tuple(_replace_pending(argument, completed) for argument in value.args)
    if arguments == value.args:
        return value
    if (
        isinstance(value, Expr | Rel)
        and not isinstance(value, UNEVALUATED_SYMBOLIC_TYPES)
        and any(argument.has(*UNEVALUATED_SYMBOLIC_TYPES) for argument in arguments)
    ):
        return value.func(*arguments, evaluate=False)
    return rebuild_symbolic_operation(value, arguments)


def transform_deferred(
    value: Basic,
    function: Callable[[Basic], Basic],
    *,
    pending_function: Callable[[Basic], Basic] | None = None,
    preserve_pending: bool = False,
    mask_root: bool = True,
    mask_pending: bool = True,
    opaque_values: Collection[Basic] = (),
    retained_constants: set[Basic] | None = None,
) -> Basic:
    pending_masks: dict[Basic, Basic] = {
        pending: Dummy("pending_operation")
        for pending in value.atoms(*UNEVALUATED_SYMBOLIC_TYPES)
        if mask_pending and (mask_root or pending != value)
    }
    constant_masks = {constant: Dummy("numeric_constant") for constant in opaque_values}
    masks = {**constant_masks, **pending_masks}
    masked = value.xreplace(masks)
    transformed = function(masked)
    if not masks:
        return transformed
    if preserve_pending and any(
        masked.has(marker) and not transformed.has(marker) for marker in pending_masks.values()
    ):
        if retained_constants is not None:
            retained_constants.update(
                constant for constant in constant_masks if value.has(constant)
            )
        return value
    if retained_constants is not None:
        retained_constants.update(
            constant for constant, marker in constant_masks.items() if transformed.has(marker)
        )
    restored = {
        marker: (
            pending
            if pending_function is None or pending not in pending_masks
            else pending_function(pending)
        )
        for pending, marker in masks.items()
        if transformed.has(marker)
    }
    return _replace_pending(transformed, restored)


def substitute_symbols(value: Basic, point: Substitution, *, simultaneous: bool = False) -> Basic:
    for symbol, replacement in point.items():
        if isinstance(symbol, Symbol) and isinstance(replacement, Expr):
            value = prepare_substitution(value, symbol, replacement)
    return transform_deferred(
        value,
        lambda masked: _substitute_staged(masked, point, simultaneous=simultaneous),
        pending_function=lambda pending: _substitute_pending(pending, point, simultaneous),
    )


def _substitute_pending(value: Basic, point: Substitution, simultaneous: bool) -> Basic:
    if isinstance(value, Derivative):
        return _substitute_staged(value, point, simultaneous=simultaneous)
    if isinstance(value, Limit):
        point = {key: replacement for key, replacement in point.items() if key != value.args[1]}
    return transform_deferred(
        value,
        lambda masked: _substitute_staged(masked, point, simultaneous=simultaneous),
        pending_function=lambda pending: _substitute_pending(pending, point, simultaneous),
        mask_root=False,
    )


def _substitute_staged(value: Basic, point: Substitution, *, simultaneous: bool) -> Basic:
    return substitute_with_composition_masks(
        value,
        point,
        simultaneous=simultaneous,
        substitute=partial(substitute_symbols, simultaneous=True),
    )


def compose_symbol_substitutions(
    symbols: Collection[Symbol],
    bindings: Sequence[tuple[Symbol, Expr]],
    point: Substitution,
) -> tuple[tuple[Symbol, Expr], ...]:
    previous = dict(bindings)
    return tuple(
        (
            symbol,
            require_expression(substitute_symbols(previous.get(symbol, symbol), point), position=1),
        )
        for symbol in sorted(symbols, key=default_sort_key)
    )


def substitute_operation_operands(value: Expr, point: Substitution) -> Expr:
    if isinstance(value, Add) and value.is_number and value.has(Float) and value.has(Pow):
        components = bounded_numeric_components(value)
        if components is not None:
            return components[0] + I * components[1]
    if not (
        isinstance(value, Add | Mul | Pow | Mod | floor)
        or isinstance(value, Function)
        and all(isinstance(argument, Expr) for argument in value.args)
    ):
        found = require_expression(substitute_symbols(value, point, simultaneous=True), position=1)
        if (indexed := nonfinite_indexed_value(found)) is not None:
            return indexed
        if (
            not found.has(*UNEVALUATED_SYMBOLIC_TYPES)
            and found.is_number
            and found.has(oo)
            and found not in (oo, -oo)
        ):
            return evaluate_symbolic_precision(found, DISPLAY_SIGNIFICANT_DIGITS)
        return found
    arguments = [
        substitute_operation_operands(require_expression(argument, position=1), point)
        for argument in value.args
    ]
    return require_expression(rebuild_symbolic_operation(value, tuple(arguments)), position=1)


def prepare_substitution(target: Basic, symbol: Symbol, point: Expr) -> Basic:
    if point == symbol or not point.free_symbols or symbol not in target.free_symbols:
        return target
    replacements: dict[Basic, Basic] = {}
    bindings = target.atoms(Integral, Sum, Product, Limit)
    names = {parameter.name for parameter in target.free_symbols | point.free_symbols}
    for original_derivative in sorted(
        target.atoms(Derivative), key=lambda derivative: len(derivative.atoms(Derivative))
    ):
        derivative = replace_symbolic_nodes(original_derivative, dict(replacements))
        if not isinstance(derivative, Derivative) or symbol not in derivative.free_symbols:
            continue
        coordinates = {coordinate for coordinate, _count in derivative.variable_count}
        captured = (
            symbol not in coordinates
            and bool(coordinates & point.free_symbols & derivative.expr.free_symbols)
        ) or (
            symbol in coordinates
            and isinstance(point, Symbol)
            and point in derivative.expr.free_symbols - coordinates
        )
        if not captured:
            continue
        renamed_coordinates: dict[Symbol, Dummy] = {
            coordinate: _coordinate_dummy(coordinate, names)
            for coordinate in sorted(coordinates, key=default_sort_key)
            if isinstance(coordinate, Symbol)
        }
        renaming: dict[Basic, Basic] = dict(renamed_coordinates.items())
        replacements[original_derivative] = Subs(
            require_expression(replace_symbolic_nodes(derivative, renaming), position=1),
            tuple(renamed_coordinates.values()),
            tuple(renamed_coordinates),
        )
    for original in sorted(
        bindings, key=lambda binding: len(binding.atoms(Integral, Sum, Product, Limit))
    ):
        binding = replace_symbolic_nodes(original, dict(replacements))
        if not isinstance(binding, Integral | Sum | Product | Limit):
            continue
        if symbol not in binding.free_symbols:
            continue
        if isinstance(binding, Limit):
            coordinate = binding.args[1]
            if isinstance(coordinate, Symbol) and coordinate in point.free_symbols:
                replacements[original] = replace_symbolic_nodes(
                    binding, {coordinate: _coordinate_dummy(coordinate, names)}
                )
            continue
        indefinite: set[Symbol] = (
            {boundary[0] for boundary in binding.limits if len(boundary) == 1}
            if isinstance(binding, Integral)
            else set()
        )
        coordinates = set(binding.bound_symbols) | indefinite
        captured = (
            bool(coordinates & point.free_symbols)
            or any(
                isinstance(coordinate, Dummy) and str(coordinate) in names
                for coordinate in coordinates
            )
            or (
                symbol in indefinite
                and bool(point.free_symbols & (binding.free_symbols - indefinite))
            )
        )
        if captured:
            if isinstance(binding, Integral) and indefinite:
                binding = Integral(
                    binding.function,
                    *(
                        (boundary[0], boundary[0]) if len(boundary) == 1 else boundary
                        for boundary in binding.limits
                    ),
                )
            masks = {
                coordinate: _coordinate_dummy(coordinate, names)
                for coordinate in set(binding.bound_symbols) & binding.free_symbols
            }
            renamed = replace_symbolic_nodes(
                _substitute_staged(binding, masks, simultaneous=False),
                {
                    coordinate: _coordinate_dummy(coordinate, names)
                    for coordinate in binding.bound_symbols
                },
            )
            binding = replace_symbolic_nodes(
                renamed, {mask: coordinate for coordinate, mask in masks.items()}
            )
        replacements[original] = binding
    return replace_symbolic_nodes(target, replacements)


def _coordinate_dummy(coordinate: Symbol, names: set[str]) -> Dummy:
    name = coordinate.name
    while f"_{name}" in names:
        name = f"_{name}"
    names.add(f"_{name}")
    return Dummy(name, **coordinate.assumptions0)
