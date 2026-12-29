"""SoAI - Lossless JSON decimal token serialization [backend/core/serialization/json_decimal_serialization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.serialization.json import (
    serialize_json_compact_stable,
    serialize_json_compact_stable_strict,
    serialize_json_string_strict,
)
from core.serialization.json_numbers import JSONDecimalNumber
from core.serialization.json_type_guards import is_json_sequence_candidate

if TYPE_CHECKING:
    from collections.abc import Callable, Hashable, Iterable, Iterator

    from core.types.json import JSONValue

    type JSONIntegerEncoder = Callable[[int, tuple[Hashable, ...], JSONValue], str]

__all__ = ("serialize_json_preserving_decimal_tokens",)


def serialize_json_preserving_decimal_tokens(
    value: JSONValue,
    *,
    integer_encoder: JSONIntegerEncoder | None = None,
    token_paths: Iterable[tuple[Hashable, ...]] | None = None,
    sort_keys: bool = True,
) -> str:
    prefixes = (
        None
        if token_paths is None
        else frozenset(path[:index] for path in token_paths for index in range(len(path) + 1))
    )
    return "".join(
        _decimal_json_parts(
            value,
            set(),
            root=value,
            path=(),
            integer_encoder=integer_encoder,
            token_prefixes=prefixes,
            sort_keys=sort_keys,
        )
    )


def _decimal_json_parts(
    value: JSONValue,
    ancestors: set[int],
    *,
    root: JSONValue,
    path: tuple[Hashable, ...],
    integer_encoder: JSONIntegerEncoder | None,
    token_prefixes: frozenset[tuple[Hashable, ...]] | None,
    sort_keys: bool,
) -> Iterator[str]:
    if token_prefixes is not None and path not in token_prefixes:
        yield serialize_json_compact_stable(value, sort_keys=sort_keys)
        return
    if isinstance(value, JSONDecimalNumber):
        yield value.json_token()
        return
    if isinstance(value, int) and not isinstance(value, bool) and integer_encoder is not None:
        yield integer_encoder(value, path, root)
        return
    if not isinstance(value, Mapping) and not is_json_sequence_candidate(value):
        yield serialize_json_compact_stable(value)
        return

    identity = id(value)
    if identity in ancestors:
        raise ValueError("Circular reference detected")
    ancestors.add(identity)
    if isinstance(value, Mapping):
        yield "{"
        for index, key in enumerate(sorted(value) if sort_keys else value):
            if index:
                yield ","
            yield _encoded_json_key(key)
            yield ":"
            yield from _decimal_json_parts(
                value[key],
                ancestors,
                root=root,
                path=(*path, key),
                integer_encoder=integer_encoder,
                token_prefixes=token_prefixes,
                sort_keys=sort_keys,
            )
        yield "}"
    elif is_json_sequence_candidate(value):
        yield "["
        for index, item in enumerate(value):
            if index:
                yield ","
            yield from _decimal_json_parts(
                item,
                ancestors,
                root=root,
                path=(*path, index),
                integer_encoder=integer_encoder,
                token_prefixes=token_prefixes,
                sort_keys=sort_keys,
            )
        yield "]"
    ancestors.remove(identity)


def _encoded_json_key(key: Hashable) -> str:
    if isinstance(key, str):
        return serialize_json_string_strict(key)
    if key is None or isinstance(key, int | float):
        return serialize_json_string_strict(serialize_json_compact_stable_strict(key))
    raise TypeError("Unsupported JSON object key")
