"""SoAI - Exact JSON decimal numbers [backend/core/serialization/json_numbers.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
import re
from decimal import Decimal, DecimalException
from typing import override

from core.validation.decimal_tokens import parse_exact_decimal_token

__all__ = ("JSONDecimalNumber", "exact_json_decimal_integer")


class JSONDecimalNumber(float):
    __slots__ = ("_decimal_text",)

    @override
    def __new__(cls, decimal_text: str) -> JSONDecimalNumber:
        return super().__new__(cls, decimal_text)

    def __init__(self, decimal_text: str) -> None:
        self._decimal_text = decimal_text

    @property
    def decimal_text(self) -> str:
        return self._decimal_text

    def json_token(self) -> str:
        token = self.decimal_text
        if not math.isfinite(self) or not re.fullmatch(
            r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", token
        ):
            raise ValueError("Invalid JSON decimal token.")
        canonical = repr(float(self))
        try:
            return canonical if parse_exact_decimal_token(token) == Decimal(canonical) else token
        except DecimalException:
            return token


def exact_json_decimal_integer(value: JSONDecimalNumber) -> int | None:
    if not math.isfinite(value):
        return None
    try:
        decimal_value = parse_exact_decimal_token(value.decimal_text)
        if decimal_value != decimal_value.to_integral_value():
            return None
        return int(decimal_value)
    except DecimalException:
        return None
