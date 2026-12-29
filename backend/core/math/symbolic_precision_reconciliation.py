"""SoAI - Reconcile symbolic history with native result precision [backend/core/math/symbolic_precision_reconciliation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from sympy import (
    And,
    Dict,
    Eq,
    Equality,
    Expr,
    ImmutableMatrix,
    Max,
    Min,
    Not,
    Piecewise,
    sstr,
    true,
)

from core.math.symbolic_complex_admission import numeric_components_for_precision
from core.math.symbolic_precision_evidence import (
    alternative_symbolic_precision,
    carry_symbolic_precision,
    infer_symbolic_precision,
    transformed_symbolic_precision,
)
from core.math.symbolic_values import (
    SymbolicOutcome,
    SymbolicPrecisionEvidence,
)

if TYPE_CHECKING:
    from sympy.logic.boolalg import Boolean

    from core.math.symbolic_values import SymbolicValue

__all__ = ("precision_alternative_values", "reconcile_symbolic_precision")


@dataclass(frozen=True, slots=True)
class _Reconciliation:
    value: SymbolicValue
    evidence: SymbolicPrecisionEvidence
    native: SymbolicPrecisionEvidence
    parts: tuple[tuple[SymbolicValue, SymbolicPrecisionEvidence], ...]
    alternatives: tuple[tuple[Boolean, SymbolicValue | None, SymbolicPrecisionEvidence], ...]


def reconcile_symbolic_precision(
    value: SymbolicValue, evidence: SymbolicPrecisionEvidence
) -> SymbolicPrecisionEvidence:
    completed: dict[tuple[int, int], SymbolicPrecisionEvidence] = {}
    records: dict[tuple[int, int], _Reconciliation] = {}
    native_by_value: dict[int, SymbolicPrecisionEvidence] = {}
    pending = [(value, evidence, False)]
    while pending:
        current, history, ready = pending.pop()
        key = (id(current), id(history))
        if key in completed:
            continue
        if not ready:
            if id(current) not in native_by_value:
                native_by_value[id(current)] = infer_symbolic_precision(current)
            record = _prepare(current, history, native_by_value[id(current)])
            records[key] = record
            if not record.native.precisions() and not record.parts and not record.alternatives:
                completed[key] = history
                continue
            pending.append((current, history, True))
            pending.extend((part, source, False) for part, source in record.parts)
            pending.extend(
                (part, source, False)
                for _guard, part, source in record.alternatives
                if part is not None
            )
            continue
        record = records[key]
        result = record.evidence
        if record.alternatives:
            result = alternative_symbolic_precision(
                [
                    (
                        guard,
                        completed[id(part), id(source)] if part is not None else source,
                    )
                    for guard, part, source in record.alternatives
                ],
                condition_bits=result.condition_bits,
            )
        native = record.native
        if record.parts:
            result = replace(
                result,
                bits=None,
                inherited_bits=None,
                parts=tuple(completed[id(part), id(source)] for part, source in record.parts),
            )
            native = replace(native, bits=None, parts=())
        updated = replace(
            result,
            bits=_minimum(result.bits, native.bits),
            condition_bits=_minimum(result.condition_bits, native.condition_bits),
        )
        completed[key] = _reuse_evidence(history, updated)
    return completed[id(value), id(evidence)]


def _reuse_evidence(
    original: SymbolicPrecisionEvidence, updated: SymbolicPrecisionEvidence
) -> SymbolicPrecisionEvidence:
    unchanged = (
        updated.bits == original.bits
        and updated.inherited_bits == original.inherited_bits
        and updated.condition_bits == original.condition_bits
        and len(updated.parts) == len(original.parts)
        and all(
            first is second for first, second in zip(updated.parts, original.parts, strict=True)
        )
        and len(updated.alternatives) == len(original.alternatives)
        and all(
            first_guard == second_guard and first is second
            for (first_guard, first), (second_guard, second) in zip(
                updated.alternatives, original.alternatives, strict=True
            )
        )
    )
    return original if unchanged else updated


def _prepare(
    value: SymbolicValue, evidence: SymbolicPrecisionEvidence, native: SymbolicPrecisionEvidence
) -> _Reconciliation:
    values = _part_values(value, evidence)
    if evidence.parts and values and len(evidence.parts) != len(values):
        evidence = carry_symbolic_precision(value, [transformed_symbolic_precision(evidence)])
    histories = evidence.parts or (replace(evidence, condition_bits=None, alternatives=()),) * len(
        values
    )
    return _Reconciliation(
        value,
        evidence,
        native,
        tuple(zip(values, histories, strict=True)) if values else (),
        precision_alternative_values(value, evidence),
    )


def _part_values(
    value: SymbolicValue, evidence: SymbolicPrecisionEvidence
) -> tuple[SymbolicValue, ...]:
    if isinstance(value, list | ImmutableMatrix):
        return tuple(value)
    if isinstance(value, Dict):
        return tuple(item for _key, item in sorted(value.items(), key=lambda pair: sstr(pair[0])))
    if isinstance(value, SymbolicOutcome):
        return tuple(case for _condition, case in value.cases) if value.cases else value.items
    components = numeric_components_for_precision(value)
    if components is not None and (value not in components or len(evidence.parts) == 2):
        return components
    return ()


def precision_alternative_values(
    value: SymbolicValue, evidence: SymbolicPrecisionEvidence
) -> tuple[tuple[Boolean, SymbolicValue | None, SymbolicPrecisionEvidence], ...]:
    if not evidence.alternatives:
        return ()
    if not isinstance(value, Piecewise):
        selected = _selector_values(value, evidence)
        if selected is not None:
            return selected
        common = value if isinstance(value, Expr) and not value.has(Piecewise, Min, Max) else None
        return tuple((guard, common, history) for guard, history in evidence.alternatives)
    branches: dict[Boolean, Expr] = {}
    reached: Boolean = true
    for branch in value.args:
        branches[And(reached, branch.cond)] = branch.expr
        reached = And(reached, Not(branch.cond))
    return tuple((guard, branches.get(guard), history) for guard, history in evidence.alternatives)


def _selector_values(
    value: SymbolicValue, evidence: SymbolicPrecisionEvidence
) -> tuple[tuple[Boolean, SymbolicValue | None, SymbolicPrecisionEvidence], ...] | None:
    first = evidence.alternatives[0][0]
    if not isinstance(value, Expr) or not isinstance(first, Equality):
        return None
    original = first.lhs
    if not isinstance(original, Min | Max) or any(
        not isinstance(guard, Equality) or guard.lhs != original
        for guard, _history in evidence.alternatives
    ):
        return None
    histories = {
        guard.rhs: history
        for guard, history in evidence.alternatives
        if isinstance(guard, Equality)
    }
    boundaries = tuple(histories)
    candidates = [
        candidate for candidate in value.atoms(type(original)) if candidate not in histories
    ]
    selected = (
        value
        if isinstance(value, Min | Max) and value.func is original.func
        else original if original in candidates else candidates[0] if len(candidates) == 1 else None
    )
    if not isinstance(selected, Min | Max):
        return None
    original_leaves = set(_selector_leaves(original))
    histories = {
        candidate: history
        for candidate, history in histories.items()
        if set(_selector_leaves(candidate)) <= original_leaves
    }
    leaves = _selector_leaves(selected, boundaries)
    changed = {
        candidate: history for candidate, history in histories.items() if candidate not in leaves
    }
    return tuple(
        (Eq(selected, leaf, evaluate=False), leaf, _leaf_history(leaf, histories, changed))
        for leaf in leaves
    )


def _leaf_history(
    leaf: Expr,
    histories: dict[Expr, SymbolicPrecisionEvidence],
    changed: dict[Expr, SymbolicPrecisionEvidence],
) -> SymbolicPrecisionEvidence:
    if leaf in histories:
        return histories[leaf]
    containing = [
        history for candidate, history in changed.items() if leaf in _selector_leaves(candidate)
    ]
    possible = containing or list(changed.values())
    return (
        possible[0]
        if len(possible) == 1
        else transformed_symbolic_precision(
            alternative_symbolic_precision([(true, history) for history in possible])
        )
    )


def _selector_leaves(value: Expr, boundaries: tuple[Expr, ...] = ()) -> tuple[Expr, ...]:
    leaves: set[Expr] = set()
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, Min | Max) and current not in boundaries:
            pending.extend(argument for argument in current.args if isinstance(argument, Expr))
        else:
            leaves.add(current)
    return tuple(sorted(leaves, key=sstr))


def _minimum(first: int | None, second: int | None) -> int | None:
    return min((bits for bits in (first, second) if bits is not None), default=None)
