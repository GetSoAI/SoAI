"""SoAI - Scoped precision for symbolic bindings [backend/core/math/symbolic_binding_precision.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from sympy import Basic, Dict, Expr, ImmutableMatrix, Piecewise, Symbol, sstr
from sympy.logic.boolalg import Boolean

from core.math.symbolic_bindings import substitute_symbols
from core.math.symbolic_precision_evidence import (
    alternative_symbolic_precision,
    carry_symbolic_precision,
    symbolic_entry_value,
)
from core.math.symbolic_values import (
    SymbolicConvertedValue,
    SymbolicOutcome,
    SymbolicPrecisionEvidence,
    equation_dependencies,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from core.math.symbolic_values import DomainRestriction, SymbolicValue

__all__ = ("binding_symbolic_precision",)


def binding_symbolic_precision(
    name: str,
    value: SymbolicValue,
    arguments: Sequence[SymbolicConvertedValue],
    *,
    restrictions: Sequence[DomainRestriction],
) -> SymbolicPrecisionEvidence | None:
    if name == "solve":
        return _solve_precision(value, arguments)
    if name != "subs" or len(arguments) != 3:
        return None
    original, coordinate, replacement = arguments
    if not isinstance(coordinate.value, Symbol) or not isinstance(original.value, Basic):
        return None
    if restrictions:
        if replacement.precision.precisions():
            return None
        bound = _bound_alternative_precision(original.precision, coordinate.value, replacement)
        return _shape_bound_precision(value, bound) if bound is not None else None
    if isinstance(original.value, ImmutableMatrix) and isinstance(value, ImmutableMatrix):
        return replace(
            original.precision,
            parts=tuple(
                _substituted_precision(
                    symbolic_entry_value(original, index), coordinate.value, replacement, entry
                )
                for index, entry in enumerate(value)
            ),
        )
    return _substituted_precision(original, coordinate.value, replacement, value)


def _substituted_precision(
    original: SymbolicConvertedValue,
    coordinate: Symbol,
    replacement: SymbolicConvertedValue,
    value: SymbolicValue,
) -> SymbolicPrecisionEvidence:
    alternatives = _bound_alternative_precision(original.precision, coordinate, replacement)
    if alternatives is not None:
        if (
            replacement.precision.precisions()
            and isinstance(original.value, Basic)
            and coordinate in original.value.free_symbols
        ):
            if not isinstance(original.value, Piecewise) or any(
                coordinate in branch.expr.free_symbols for branch in original.value.args
            ):
                return carry_symbolic_precision(value, [alternatives, replacement.precision])
        return _shape_bound_precision(value, alternatives)
    if (
        isinstance(original.value, Basic)
        and coordinate not in original.value.free_symbols
        and value == original.value
    ):
        return original.precision
    return carry_symbolic_precision(value, [original.precision, replacement.precision])


def _shape_bound_precision(
    value: SymbolicValue, evidence: SymbolicPrecisionEvidence
) -> SymbolicPrecisionEvidence:
    return evidence if evidence.parts else carry_symbolic_precision(value, [evidence])


def _bound_alternative_precision(
    evidence: SymbolicPrecisionEvidence,
    coordinate: Symbol,
    replacement: SymbolicConvertedValue,
) -> SymbolicPrecisionEvidence | None:
    if not isinstance(replacement.value, Expr):
        return None
    found = False
    completed: dict[int, SymbolicPrecisionEvidence] = {}
    guards: dict[Boolean, Boolean] = {}
    pending = [(evidence, False)]
    while pending:
        current, ready = pending.pop()
        identity = id(current)
        if identity in completed:
            continue
        children = [*current.parts, *(part for _guard, part in current.alternatives)]
        if children and not ready:
            pending.append((current, True))
            pending.extend((child, False) for child in children if id(child) not in completed)
            continue
        if not current.alternatives:
            completed[identity] = replace(
                current, parts=tuple(completed[id(part)] for part in current.parts)
            )
            continue
        found = True
        alternatives: list[tuple[Boolean, SymbolicPrecisionEvidence]] = []
        conditions = [] if current.condition_bits is None else [current.condition_bits]
        for guard, part in current.alternatives:
            if guard not in guards:
                try:
                    rewritten = substitute_symbols(guard, {coordinate: replacement.value})
                except (TypeError, ValueError, ArithmeticError):
                    return None
                if not isinstance(rewritten, Boolean):
                    return None
                guards[guard] = rewritten
            alternatives.append((guards[guard], completed[id(part)]))
            if coordinate in guard.free_symbols:
                conditions.extend(replacement.precision.precisions())
        completed[identity] = alternative_symbolic_precision(
            alternatives, condition_bits=min(conditions, default=None)
        )
    return completed[id(evidence)] if found else None


def _inherited_precision(evidence: SymbolicPrecisionEvidence) -> SymbolicPrecisionEvidence:
    inherited = max(evidence.inherited_precisions(), default=None)
    return SymbolicPrecisionEvidence(
        bits=inherited,
        inherited_bits=inherited,
        condition_bits=min(evidence.condition_precisions(), default=None),
    )


def _solve_precision(
    value: SymbolicValue, arguments: Sequence[SymbolicConvertedValue]
) -> SymbolicPrecisionEvidence:
    sources = [_inherited_precision(argument.precision) for argument in arguments]
    scoped = _coordinate_precision(value, arguments)
    if scoped is None or not isinstance(value, SymbolicOutcome):
        return carry_symbolic_precision(value, sources)
    evidence = carry_symbolic_precision(value, sources, propagate_parts=False)
    return replace(
        evidence,
        parts=tuple(
            SymbolicPrecisionEvidence(
                parts=tuple(
                    carry_symbolic_precision(entry, [*scoped[coordinate], precision])
                    for (coordinate, entry), precision in zip(
                        sorted(item.items(), key=lambda pair: sstr(pair[0])),
                        item_evidence.parts,
                        strict=True,
                    )
                    if isinstance(coordinate, Symbol)
                )
            )
            for item, item_evidence in zip(value.items, evidence.parts, strict=True)
            if isinstance(item, Dict)
        ),
    )


def _coordinate_precision(
    value: SymbolicValue, arguments: Sequence[SymbolicConvertedValue]
) -> dict[Symbol, tuple[SymbolicPrecisionEvidence, ...]] | None:
    if (
        len(arguments) != 2
        or not isinstance(value, SymbolicOutcome)
        or value.cases
        or not value.items
        or any(value.item_restrictions)
    ):
        return None
    equations, unknowns = arguments
    if not isinstance(equations.value, list) or not isinstance(unknowns.value, list):
        return None
    coordinates = {item for item in unknowns.value if isinstance(item, Symbol)}
    if len(coordinates) != len(unknowns.value):
        return None
    targets = [equation for equation in equations.value if isinstance(equation, Basic)]
    if len(targets) != len(equations.value) or any(
        not isinstance(item, Dict)
        or {coordinate for coordinate, _entry in item.items()} != coordinates
        or any(entry.free_symbols & coordinates for _coordinate, entry in item.items())
        for item in value.items
    ):
        return None
    dependencies = equation_dependencies(targets, coordinates)
    if not all(dependencies.values()):
        return None
    inherited = tuple(map(_inherited_precision, equations.precision.parts))
    return {
        coordinate: tuple(inherited[index] for index in indices)
        for coordinate, indices in dependencies.items()
    }
