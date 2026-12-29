"""SoAI - Dependency-free strict JSON decoding [backend/core/serialization/strict_json.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Never

from core.serialization.json_numbers import JSONDecimalNumber

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Hashable, Iterable, Mapping

    from core.types.json import JSONValue

    type StrictJSONValue = (
        None | bool | int | float | str | list[StrictJSONValue] | dict[str, StrictJSONValue]
    )
    type StrictJSONDecoder = Callable[..., StrictJSONValue]
    type StrictJSONOriginalMembers = Callable[
        [Mapping[str, JSONValue]], Collection[tuple[str, JSONValue]]
    ]
    type StrictJSONUniqueKeyObjects = Callable[
        [StrictJSONValue, StrictJSONOriginalMembers], Iterable[Mapping[str, JSONValue]]
    ]
    type StrictJSONIntegerParser = Callable[[str, tuple[Hashable, ...], StrictJSONValue], int]

__all__ = (
    "StrictJSONDuplicateKeyError",
    "StrictJSONIntegerTokenScope",
    "StrictJSONNonFiniteError",
    "decode_strict_json",
)


class StrictJSONDuplicateKeyError(ValueError):
    __slots__ = ()


class StrictJSONNonFiniteError(ValueError):
    __slots__ = ()


@dataclass(frozen=True, slots=True)
class StrictJSONIntegerTokenScope:
    path_depth: int
    max_tokens: int


class _JSONIntegerToken(str):
    __slots__ = ()


def _read_integer_token(
    token: str,
    *,
    max_digits: int | None,
    max_tokens: int,
    deferred: list[_JSONIntegerToken],
) -> int | _JSONIntegerToken:
    try:
        return int(token)
    except ValueError as exception:
        if max_digits is None or len(token) - token.startswith("-") > max_digits:
            raise ValueError("JSON integer token exceeds its size limit.") from exception
        if len(deferred) >= max_tokens:
            raise ValueError("JSON integer token budget exceeded.") from exception
        value = _JSONIntegerToken(token)
        deferred.append(value)
        return value


def _capture_integer_object_pairs(
    pairs: list[tuple[str, StrictJSONValue]],
    *,
    records: dict[int, list[tuple[str, StrictJSONValue]]],
    deferred: list[_JSONIntegerToken],
    reject_duplicate_keys: bool,
    duplicates: list[dict[str, StrictJSONValue]] | None,
) -> dict[str, StrictJSONValue]:
    parsed = _reject_duplicate_object_pairs(pairs) if reject_duplicate_keys else dict(pairs)
    has_duplicate_keys = duplicates is not None and len(parsed) != len(pairs)
    if duplicates is not None and has_duplicate_keys:
        duplicates.append(parsed)
    if has_duplicate_keys or deferred:
        records[id(parsed)] = pairs
    return parsed


def _reject_nonfinite_constant(constant: str) -> Never:
    raise StrictJSONNonFiniteError(f"Non-finite JSON number is not allowed: {constant}")


def _reject_duplicate_object_pairs(
    pairs: list[tuple[str, StrictJSONValue]],
) -> dict[str, StrictJSONValue]:
    parsed: dict[str, StrictJSONValue] = {}
    for key, value in pairs:
        if key in parsed:
            raise StrictJSONDuplicateKeyError(f"Duplicate JSON object key is not allowed: {key}")
        parsed[key] = value
    return parsed


def _json_structural_depth_exceeds(raw_text: str, *, limit: int) -> bool:
    depth = 0
    in_string = False
    escaped = False
    for character in raw_text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "{[":
            depth += 1
            if depth > limit:
                return True
        elif character in "}]" and depth > 0:
            depth -= 1
    return False


def decode_strict_json(
    raw: str | bytes,
    *,
    decoder: StrictJSONDecoder,
    field: str = "json",
    max_depth: int | None = None,
    strict_utf8: bool = False,
    reject_duplicate_keys: bool = False,
    unique_key_objects: StrictJSONUniqueKeyObjects | None = None,
    preserve_decimal_tokens: bool = False,
    integer_parser: StrictJSONIntegerParser | None = None,
    max_integer_token_digits: int | None = None,
    max_integer_tokens: int = 0,
    integer_token_scope: StrictJSONIntegerTokenScope | None = None,
) -> StrictJSONValue:
    normalized_field = field.strip() or "json"
    if isinstance(raw, bytes):
        try:
            raw_text = raw.decode("utf-8", errors="strict" if strict_utf8 else "replace")
        except UnicodeDecodeError as exception:
            raise ValueError(f"{normalized_field} must be valid UTF-8.") from exception
    else:
        raw_text = raw
    if max_depth is not None and _json_structural_depth_exceeds(raw_text, limit=max_depth):
        raise ValueError(f"{normalized_field} exceeds maximum JSON nesting depth.")
    deferred: list[_JSONIntegerToken] = []
    object_pairs: dict[int, list[tuple[str, StrictJSONValue]]] = {}
    duplicates: list[dict[str, StrictJSONValue]] = []
    parsed = decoder(
        raw_text,
        parse_constant=_reject_nonfinite_constant,
        object_pairs_hook=(
            partial(
                _capture_integer_object_pairs,
                records=object_pairs,
                duplicates=duplicates if unique_key_objects is not None else None,
                deferred=deferred,
                reject_duplicate_keys=reject_duplicate_keys,
            )
            if integer_parser is not None or unique_key_objects is not None
            else _reject_duplicate_object_pairs if reject_duplicate_keys else None
        ),
        parse_float=JSONDecimalNumber if preserve_decimal_tokens else None,
        parse_int=(
            partial(
                _read_integer_token,
                max_digits=max_integer_token_digits,
                max_tokens=max_integer_tokens,
                deferred=deferred,
            )
            if integer_parser is not None
            else None
        ),
    )
    if duplicates and unique_key_objects is not None:
        duplicate_ids = {id(item) for item in duplicates}

        def original_members(item: Mapping[str, JSONValue]) -> Collection[tuple[str, JSONValue]]:
            return object_pairs.get(id(item), item.items())

        if any(id(item) in duplicate_ids for item in unique_key_objects(parsed, original_members)):
            raise StrictJSONDuplicateKeyError(
                "Duplicate JSON object key in an object requiring unique keys."
            )
    if deferred and integer_parser is not None:
        if integer_token_scope is not None:
            integer_parser = _scoped_integer_parser(integer_parser, integer_token_scope)
        parsed = _resolve_integer_tokens(
            parsed, root=parsed, path=(), parser=integer_parser, object_pairs=object_pairs
        )
    _validate_strict_json_value(parsed, field=normalized_field)
    return parsed


def _scoped_integer_parser(
    parser: StrictJSONIntegerParser, scope: StrictJSONIntegerTokenScope
) -> StrictJSONIntegerParser:
    counts: Counter[tuple[Hashable, ...]] = Counter()

    def parse(token: str, path: tuple[Hashable, ...], root: StrictJSONValue) -> int:
        scope_path = path[: scope.path_depth]
        if counts[scope_path] >= scope.max_tokens:
            raise ValueError("JSON integer token budget exceeded for one scope.")
        counts[scope_path] += 1
        return parser(token, path, root)

    return parse


def _resolve_integer_tokens(
    value: StrictJSONValue,
    *,
    root: StrictJSONValue,
    path: tuple[Hashable, ...],
    parser: StrictJSONIntegerParser,
    object_pairs: dict[int, list[tuple[str, StrictJSONValue]]],
) -> StrictJSONValue:
    if isinstance(value, _JSONIntegerToken):
        return parser(value, path, root)
    if isinstance(value, dict):
        return {
            key: _resolve_integer_tokens(
                item, root=root, path=(*path, key), parser=parser, object_pairs=object_pairs
            )
            for key, item in object_pairs.get(id(value), value.items())
        }
    if isinstance(value, list):
        return [
            _resolve_integer_tokens(
                item, root=root, path=(*path, index), parser=parser, object_pairs=object_pairs
            )
            for index, item in enumerate(value)
        ]
    return value


def _validate_strict_json_value(value: StrictJSONValue, *, field: str) -> None:
    if value is None or isinstance(value, bool | int | str):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise StrictJSONNonFiniteError(f"{field} contains a non-finite number.")
        return
    if isinstance(value, list):
        for item in value:
            _validate_strict_json_value(item, field=field)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{field} contains a non-text object key.")
            _validate_strict_json_value(item, field=field)
        return
    raise ValueError(f"{field} contains a non-JSON value.")
