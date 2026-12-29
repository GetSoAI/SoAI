"""SoAI - Projection of symbolic infinity and undefined values [backend/core/math/symbolic_nonfinite_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import nan, oo, zoo

from core.math.result_projection import (
    OUTCOME_COMPLEX_INFINITY,
    OUTCOME_INFINITE,
    OUTCOME_UNDEFINED,
    RESULT_TYPE_INFINITY,
    RESULT_TYPE_UNDEFINED,
)
from core.math.symbolic_text import format_symbolic_text

if TYPE_CHECKING:
    from sympy import Basic

    from core.types.json import JSONDict

__all__ = ("project_symbolic_nonfinite",)


def project_symbolic_nonfinite(value: Basic, display_names: frozenset[str]) -> JSONDict | None:
    if value == oo:
        projection: JSONDict = {
            "result_type": RESULT_TYPE_INFINITY,
            "outcome": OUTCOME_INFINITE,
            "note": "positive infinity: the value grows without bound, so a sum or limit equal to it diverges",
        }
    elif value == -oo:
        projection = {
            "result_type": RESULT_TYPE_INFINITY,
            "outcome": OUTCOME_INFINITE,
            "note": "negative infinity: the value decreases without bound, so a sum or limit equal to it diverges",
        }
    elif value == zoo:
        projection = {
            "result_type": RESULT_TYPE_INFINITY,
            "outcome": OUTCOME_COMPLEX_INFINITY,
            "note": "complex infinity: the value is unbounded without a single direction, as in division by zero",
        }
    elif value == nan:
        projection = {
            "result_type": RESULT_TYPE_UNDEFINED,
            "outcome": OUTCOME_UNDEFINED,
            "note": "the expression has no defined value",
        }
    else:
        return None
    projection["result_text"] = format_symbolic_text(value, names=display_names)
    projection["exact"] = True
    return projection
