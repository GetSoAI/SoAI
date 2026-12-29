"""SoAI - Scoped precision evidence for symbolic values [backend/core/math/symbolic_precision_evidence.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from sympy import Basic, Dict, Expr, Float, ImmutableMatrix, Piecewise, false, sstr, true
from sympy.core.evalf import prec_to_dps

from core.math.symbolic_complex_admission import numeric_components_for_precision
from core.math.symbolic_complex_expansion import complex_power_expansion_is_bounded
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    SymbolicConvertedValue,
    SymbolicOutcome,
    SymbolicPrecisionEvidence,
    float_precision_bits,
)
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from sympy.logic.boolalg import Boolean

    from core.math.symbolic_values import SymbolicValue
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "alternative_symbolic_precision",
    "carry_symbolic_conditions",
    "carry_symbolic_precision",
    "combine_symbolic_precision",
    "infer_symbolic_precision",
    "independent_symbolic_precision",
    "project_float_precision",
    "project_precision_evidence",
    "symbolic_component_precision",
    "symbolic_entry_value",
    "transformed_symbolic_precision",
    "with_symbolic_working_digits",
)


def infer_symbolic_precision(value: SymbolicValue) -> SymbolicPrecisionEvidence:
    if isinstance(value, list):
        return SymbolicPrecisionEvidence(parts=tuple(map(infer_symbolic_precision, value)))
    if isinstance(value, ImmutableMatrix):
        return SymbolicPrecisionEvidence(parts=tuple(map(infer_symbolic_precision, value)))
    if isinstance(value, Dict):
        return SymbolicPrecisionEvidence(
            parts=tuple(
                infer_symbolic_precision(item)
                for _key, item in sorted(value.items(), key=lambda pair: sstr(pair[0]))
            )
        )
    if isinstance(value, SymbolicOutcome):
        return SymbolicPrecisionEvidence(
            condition_bits=min(map(float_precision_bits, value.approximate_numbers), default=None),
            parts=value.item_precision
            or tuple(
                infer_symbolic_precision(item)
                for item in (
                    [case for _condition, case in value.cases] if value.cases else value.items
                )
            ),
        )
    numbers: set[Float] = value.atoms(Float) if isinstance(value, Basic) else set()
    conditions = (
        {
            number
            for piece in value.atoms(Piecewise)
            for pair in piece.args
            for number in pair.args[1].atoms(Float)
        }
        if isinstance(value, Basic)
        else set[Float]()
    )
    components = numeric_components_for_precision(value)
    if components is not None:
        real, imaginary = components
        if value not in (real, imaginary):
            return SymbolicPrecisionEvidence(
                parts=(infer_symbolic_precision(real), infer_symbolic_precision(imaginary))
            )
    return SymbolicPrecisionEvidence(
        bits=min(map(float_precision_bits, numbers - conditions), default=None),
        condition_bits=min(map(float_precision_bits, conditions), default=None),
    )


def independent_symbolic_precision(
    value: SymbolicValue, sources: Iterable[SymbolicPrecisionEvidence]
) -> SymbolicPrecisionEvidence:
    return alternative_symbolic_precision(
        [(true, infer_symbolic_precision(value))],
        condition_bits=min(
            (bits for source in sources for bits in source.condition_precisions()), default=None
        ),
    )


def carry_symbolic_conditions(
    evidence: SymbolicPrecisionEvidence, sources: Iterable[SymbolicPrecisionEvidence]
) -> SymbolicPrecisionEvidence:
    condition = min(
        (
            source.condition_bits
            for source in (evidence, *sources)
            if source.condition_bits is not None
        ),
        default=None,
    )
    return (
        evidence
        if condition == evidence.condition_bits
        else replace(evidence, condition_bits=condition)
    )


def symbolic_component_precision(
    value: SymbolicConvertedValue, index: int
) -> SymbolicPrecisionEvidence:
    if len(value.precision.parts) == 2:
        return value.precision.parts[index]
    if (
        isinstance(value.value, Expr)
        and not value.value.has(*UNEVALUATED_SYMBOLIC_TYPES)
        and complex_power_expansion_is_bounded(value.value)
        and value.value.is_real is True
    ):
        return value.precision if index == 0 else SymbolicPrecisionEvidence()
    return value.precision


def symbolic_entry_value(value: SymbolicConvertedValue, index: int) -> SymbolicConvertedValue:
    if isinstance(value.value, ImmutableMatrix):
        return SymbolicConvertedValue(
            value.value[index],
            carry_symbolic_conditions(value.precision.parts[index], [value.precision]),
        )
    return value


def with_symbolic_working_digits(
    evidence: SymbolicPrecisionEvidence, digits: int
) -> SymbolicPrecisionEvidence:
    bits = float_precision_bits(Float(0, digits))
    visited: dict[int, SymbolicPrecisionEvidence] = {}
    for source in _precision_nodes(evidence):
        visited[id(source)] = replace(
            source,
            bits=bits if source.bits is not None else None,
            inherited_bits=bits if source.inherited_bits is not None else None,
            parts=tuple(visited[id(part)] for part in source.parts),
            alternatives=tuple((guard, visited[id(part)]) for guard, part in source.alternatives),
        )
    return visited[id(evidence)]


def transformed_symbolic_precision(
    evidence: SymbolicPrecisionEvidence,
) -> SymbolicPrecisionEvidence:
    visited: dict[int, SymbolicPrecisionEvidence] = {}
    for source in _precision_nodes(evidence):
        condition = min(source.condition_precisions(), default=None)
        visited[id(source)] = (
            alternative_symbolic_precision(
                [(guard, visited[id(part)]) for guard, part in source.alternatives],
                condition_bits=condition,
            )
            if source.alternatives
            else SymbolicPrecisionEvidence(
                bits=combine_symbolic_precision((source,)),
                inherited_bits=max(source.inherited_precisions(), default=None),
                condition_bits=condition,
            )
        )
    return visited[id(evidence)]


def _precision_nodes(evidence: SymbolicPrecisionEvidence) -> Iterable[SymbolicPrecisionEvidence]:
    visited: set[int] = set()
    pending = [(evidence, False)]
    while pending:
        source, ready = pending.pop()
        if id(source) in visited:
            continue
        if not ready:
            pending.append((source, True))
            pending.extend((part, False) for part in source.parts)
            pending.extend((part, False) for _guard, part in source.alternatives)
            continue
        visited.add(id(source))
        yield source


def alternative_symbolic_precision(
    alternatives: Sequence[tuple[Boolean, SymbolicPrecisionEvidence]],
    *,
    condition_bits: int | None = None,
) -> SymbolicPrecisionEvidence:
    viable = tuple((guard, evidence) for guard, evidence in alternatives if guard != false)
    if len(viable) == 1 and viable[0][0] == true:
        selected = viable[0][1]
        conditions = [
            *selected.condition_precisions(),
            *((condition_bits,) if condition_bits is not None else ()),
        ]
        condition = min(conditions, default=None)
        return (
            selected
            if condition == selected.condition_bits
            else replace(selected, condition_bits=condition)
        )
    sources = [evidence for _guard, evidence in viable]
    conditions = [bits for source in sources for bits in source.condition_precisions()]
    if condition_bits is not None:
        conditions.append(condition_bits)
    if sources and all(source is sources[0] for source in sources):
        condition = min(conditions, default=None)
        return (
            sources[0]
            if condition == sources[0].condition_bits
            else replace(sources[0], condition_bits=condition)
        )
    bits = min(
        (bits for source in sources for bits in source.precisions(include_conditions=False)),
        default=None,
    )
    part_count = len(sources[0].parts) if sources else 0
    parts = (
        tuple(
            alternative_symbolic_precision(
                [(guard, evidence.parts[index]) for guard, evidence in viable]
            )
            for index in range(part_count)
        )
        if part_count and all(len(source.parts) == part_count for source in sources)
        else ()
    )
    return SymbolicPrecisionEvidence(
        bits=None if parts else bits,
        inherited_bits=(
            bits if not parts and any(source.inherited_precisions() for source in sources) else None
        ),
        condition_bits=min(conditions, default=None),
        parts=parts,
        alternatives=viable if any(guard != true for guard, _evidence in viable) else (),
    )


def combine_symbolic_precision(
    sources: Iterable[SymbolicPrecisionEvidence],
) -> int | None:
    return max(
        (bits for source in sources for bits in source.precisions(include_conditions=False)),
        default=None,
    )


def project_float_precision(numbers: Iterable[Float]) -> JSONDict:
    bits = min(map(float_precision_bits, numbers), default=None)
    return (
        {"exact": True} if bits is None else {"exact": False, "working_digits": prec_to_dps(bits)}
    )


def carry_symbolic_precision(
    value: SymbolicValue,
    sources: Iterable[SymbolicPrecisionEvidence],
    *,
    propagate_parts: bool = True,
) -> SymbolicPrecisionEvidence:
    collected = tuple(sources)
    inferred = infer_symbolic_precision(value)
    if len(collected) == 1 and collected[0].alternatives:
        inferred = replace(inferred, alternatives=collected[0].alternatives)
    conditions = [
        bits for source in (inferred, *collected) for bits in source.condition_precisions()
    ]
    if conditions:
        inferred = replace(inferred, condition_bits=min(conditions))
    bits = combine_symbolic_precision(collected)
    if bits is None:
        return inferred
    inherited = max(
        (bits for source in collected for bits in source.inherited_precisions()), default=None
    )
    return _carry(inferred, bits, inherited, propagate_parts=propagate_parts)


def _carry(
    evidence: SymbolicPrecisionEvidence, bits: int, inherited: int | None, *, propagate_parts: bool
) -> SymbolicPrecisionEvidence:
    if evidence.parts and propagate_parts:
        return replace(
            evidence,
            parts=tuple(
                _carry(part, bits, inherited, propagate_parts=True) for part in evidence.parts
            ),
        )
    return replace(
        evidence,
        bits=evidence.bits if evidence.bits is not None else bits,
        inherited_bits=inherited if evidence.bits is not None else bits,
    )


def project_precision_evidence(projection: JSONDict, evidence: SymbolicPrecisionEvidence) -> None:
    parts: list[JSONValue] = []
    if isinstance(items := projection.get("items", projection.get("cases")), list):
        parts = items
    elif isinstance(values := projection.get("values"), dict):
        parts = [values[key] for key in sorted(values)]
    elif isinstance(components := projection.get("components"), dict):
        parts = [components.get("real"), components.get("imaginary")]
    if len(parts) == len(evidence.parts):
        for part, precision in zip(parts, evidence.parts, strict=True):
            if isinstance(part, dict):
                project_precision_evidence(part, precision)
    bits = evidence.precisions()
    if bits:
        digits = prec_to_dps(min(bits))
        carried = projection.get("working_digits")
        projection["exact"] = False
        projection["working_digits"] = min(carried, digits) if is_strict_int(carried) else digits
