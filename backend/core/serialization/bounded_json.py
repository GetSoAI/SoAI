"""SoAI - Bounded strict JSON serialization validation [backend/core/serialization/bounded_json.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Iterator
from itertools import chain

from core.errors.exceptions import ValidationError
from core.serialization.json import serialize_json_compact_stable_strict
from core.types.json import JSONValue

__all__ = ("require_bounded_json_value",)


def require_bounded_json_value(
    value: JSONValue, *, maximum_bytes: int, public_message: str
) -> None:
    pending: list[Iterator[JSONValue]] = [iter((value,))]
    minimum_bytes = 0
    try:
        while pending:
            try:
                entry = next(pending[-1])
            except StopIteration:
                pending.pop()
                continue
            if isinstance(entry, str):
                if len(entry) > maximum_bytes:
                    raise ValidationError(public_message)
                minimum_bytes += len(entry.encode("utf-8")) + 2
            elif isinstance(entry, dict):
                minimum_bytes += 2
                pending.append(iter(chain(entry.keys(), entry.values())))
            elif isinstance(entry, list):
                minimum_bytes += 2
                pending.append(iter(entry))
            else:
                minimum_bytes += 1
            if minimum_bytes > maximum_bytes or len(pending) > 64:
                raise ValidationError(public_message)
        if (
            len(serialize_json_compact_stable_strict(value, ensure_ascii=False).encode("utf-8"))
            > maximum_bytes
        ):
            raise ValidationError(public_message)
    except (ValidationError, ValueError, TypeError, RecursionError) as exception:
        failure = ValidationError(public_message)
        failure.public_message = public_message
        raise failure from exception
