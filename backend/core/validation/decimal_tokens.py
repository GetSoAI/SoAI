"""SoAI - Exact decimal token parsing [backend/core/validation/decimal_tokens.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, localcontext

__all__ = ("parse_exact_decimal_token",)


def parse_exact_decimal_token(token: str) -> Decimal:
    if re.fullmatch(r"[+-]?(?:0+(?:\.0*)?|\.0+)[eE][+-]?[0-9]+", token):
        return Decimal(0)
    with localcontext() as context:
        context.traps[InvalidOperation] = True
        return Decimal(token)
