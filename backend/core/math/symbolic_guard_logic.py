"""SoAI - Boolean guard certificates with unresolved component conditions [backend/core/math/symbolic_guard_logic.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import false, true
from sympy.logic.boolalg import And, Boolean, Not, Or

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = ("connect_condition", "settle_connective")


def connect_condition(connective: Boolean, parts: list[Boolean]) -> Boolean:
    if isinstance(connective, And):
        return And(*parts)
    if isinstance(connective, Or):
        return Or(*parts)
    return Not(parts[0])


def settle_connective(condition: Boolean, decide: Callable[[Boolean], Boolean]) -> Boolean:
    parts: list[Boolean] = []
    unresolved: ValueError | None = None
    for argument in condition.args:
        if not isinstance(argument, Boolean):
            continue
        try:
            settled = decide(argument)
        except ValueError as exception:
            unresolved = exception
            continue
        if (isinstance(condition, And) and settled == false) or (
            isinstance(condition, Or) and settled == true
        ):
            return settled
        parts.append(settled)
    if unresolved is not None:
        raise unresolved
    return connect_condition(condition, parts)
