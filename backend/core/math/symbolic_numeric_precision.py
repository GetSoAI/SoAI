"""SoAI - Precision of evaluated and retained numeric operands [backend/core/math/symbolic_numeric_precision.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from sympy import Expr, ImmutableMatrix, Integral

from core.math.symbolic_complex_admission import numeric_components_for_precision
from core.math.symbolic_integral_completion import nonfinite_integral_needs_deferral
from core.math.symbolic_precision_evidence import (
    alternative_symbolic_precision,
    carry_symbolic_conditions,
    carry_symbolic_precision,
    symbolic_component_precision,
    symbolic_entry_value,
    with_symbolic_working_digits,
)
from core.math.symbolic_precision_reconciliation import precision_alternative_values
from core.math.symbolic_values import (
    SymbolicConvertedValue,
    SymbolicPrecisionEvidence,
)

if TYPE_CHECKING:
    from sympy.logic.boolalg import Boolean

    from core.math.symbolic_values import SymbolicValue

    type EvidenceSource = tuple[
        SymbolicValue | None, SymbolicPrecisionEvidence, SymbolicPrecisionEvidence
    ]
    type EvidenceKey = tuple[int, int, int]

__all__ = ("numeric_symbolic_precision",)


@dataclass(frozen=True, slots=True)
class _PrecisionNode:
    source: EvidenceSource
    parts: tuple[EvidenceSource, ...]
    alternatives: tuple[tuple[Boolean, EvidenceSource], ...]


def numeric_symbolic_precision(
    value: SymbolicValue, original: SymbolicConvertedValue, digits: int
) -> SymbolicPrecisionEvidence:
    evidence = (
        SymbolicPrecisionEvidence(
            parts=tuple(
                carry_symbolic_precision(entry, [symbolic_entry_value(original, index).precision])
                for index, entry in enumerate(value)
            )
        )
        if isinstance(value, ImmutableMatrix) and isinstance(original.value, ImmutableMatrix)
        else carry_symbolic_precision(value, [original.precision])
    )
    components = numeric_components_for_precision(value)
    if components is not None and original.precision.parts:
        evidence = SymbolicPrecisionEvidence(
            parts=tuple(
                carry_symbolic_precision(part, [symbolic_component_precision(original, index)])
                for index, part in enumerate(components)
            )
        )
    requested = with_symbolic_working_digits(
        carry_symbolic_conditions(evidence, [original.precision]), digits
    )
    retained = (
        frozenset(
            pending
            for pending in original.value.atoms(Integral)
            if nonfinite_integral_needs_deferral(pending)
        )
        if isinstance(original.value, Expr | ImmutableMatrix)
        else frozenset[Integral]()
    )
    if not retained:
        return requested
    return _preserve_retained_precision(
        (original.value, original.precision, requested), digits, retained
    )


def _preserve_retained_precision(
    source: EvidenceSource, digits: int, retained: frozenset[Integral]
) -> SymbolicPrecisionEvidence:
    completed: dict[EvidenceKey, SymbolicPrecisionEvidence] = {}
    records: dict[EvidenceKey, _PrecisionNode] = {}
    pending = [(source, False)]
    while pending:
        current, ready = pending.pop()
        key = _key(current)
        if key in completed:
            continue
        if not ready:
            value, before, after = current
            if value is None or not _has_retained_integral(value, retained):
                completed[key] = before if value is None else after
                continue
            if isinstance(value, Integral) and value in retained:
                completed[key] = before
                continue
            record = _prepare(current, digits)
            records[key] = record
            pending.append((current, True))
            pending.extend((part, False) for part in record.parts)
            pending.extend((part, False) for _guard, part in record.alternatives)
            continue
        record = records[key]
        value, before, after = record.source
        if record.alternatives:
            completed[key] = alternative_symbolic_precision(
                [(guard, completed[_key(part)]) for guard, part in record.alternatives],
                condition_bits=after.condition_bits,
            )
        elif record.parts:
            completed[key] = replace(
                after,
                bits=None,
                inherited_bits=None,
                parts=tuple(completed[_key(part)] for part in record.parts),
            )
        else:
            inherited = before.inherited_precisions()
            completed[key] = (
                replace(
                    after,
                    bits=min((*inherited, *after.precisions(include_conditions=False))),
                    inherited_bits=min(inherited),
                )
                if inherited
                else after
            )
    return completed[_key(source)]


def _prepare(source: EvidenceSource, digits: int) -> _PrecisionNode:
    value, before, after = source
    values = (
        tuple(value)
        if isinstance(value, ImmutableMatrix)
        else (numeric_components_for_precision(value) or () if len(before.parts) == 2 else ())
    )
    parts = (
        tuple(zip(values, before.parts, after.parts, strict=True))
        if len(values) == len(before.parts) == len(after.parts)
        else ()
    )
    updated = dict(after.alternatives)
    alternatives = (
        tuple(
            (
                guard,
                (
                    branch,
                    precision,
                    (
                        updated[guard]
                        if guard in updated
                        else with_symbolic_working_digits(precision, digits)
                    ),
                ),
            )
            for guard, branch, precision in precision_alternative_values(value, before)
        )
        if value is not None
        else ()
    )
    return _PrecisionNode(source, parts, alternatives)


def _key(source: EvidenceSource) -> EvidenceKey:
    value, before, after = source
    return id(value), id(before), id(after)


def _has_retained_integral(value: SymbolicValue, retained: frozenset[Integral]) -> bool:
    return isinstance(value, Expr | ImmutableMatrix) and bool(value.atoms(Integral) & retained)
