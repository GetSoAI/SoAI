"""SoAI - Preserve function dependencies through native substitution staging [backend/core/math/symbolic_composition_staging.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import Basic, Dummy, Function, Symbol, default_sort_key

from core.math.symbolic_function_endpoints import retained_function_compositions
from core.math.symbolic_integer_budget import (
    SUBSTITUTION_BINDERS,
    replace_symbolic_nodes,
    substitute_with_integer_budget,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.math.symbolic_values import Substitution

__all__ = ("substitute_with_composition_masks",)


class _Composition(Function): ...


def substitute_with_composition_masks(
    value: Basic,
    point: Substitution,
    *,
    simultaneous: bool,
    substitute: Callable[[Basic, Substitution], Basic],
) -> Basic:
    if not value.has(*SUBSTITUTION_BINDERS):
        return substitute_with_integer_budget(value, point, simultaneous=simultaneous)
    masks: dict[Basic, Basic] = {}
    originals: dict[Dummy, tuple[Basic, tuple[Symbol, ...]]] = {}
    for composition in retained_function_compositions(value):
        symbols = tuple(sorted(composition.free_symbols, key=default_sort_key))
        if not symbols:
            continue
        marker = Dummy("retained_composition")
        masks[composition] = _Composition(marker, *symbols)
        originals[marker] = (composition, symbols)
    masked = replace_symbolic_nodes(value, masks) if masks else value
    result = substitute_with_integer_budget(masked, point, simultaneous=simultaneous)
    for pending in result.atoms(_Composition):
        token = pending.args[0]
        if not isinstance(token, Dummy) or token not in originals:
            continue
        original, symbols = originals[token]
        bindings: dict[Basic, Basic] = dict(zip(symbols, pending.args[1:], strict=True))
        restored = substitute(original, bindings)
        result = replace_symbolic_nodes(result, {pending: restored})
    if result.has(_Composition) or originals and result.has(*originals):
        raise ValueError("Substitution could not preserve the original function composition")
    return result
