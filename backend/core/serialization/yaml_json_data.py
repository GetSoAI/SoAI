"""SoAI - Bounded YAML 1.2 conversion to JSON-compatible data [backend/core/serialization/yaml_json_data.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from yaml import CSafeLoader
from yaml.emitter import Emitter
from yaml.error import YAMLError
from yaml.events import (
    AliasEvent,
    DocumentEndEvent,
    DocumentStartEvent,
    Event,
    MappingEndEvent,
    MappingStartEvent,
    ScalarEvent,
    SequenceEndEvent,
    SequenceStartEvent,
    StreamEndEvent,
    StreamStartEvent,
)

from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.serialization.json_decimal_serialization import serialize_json_preserving_decimal_tokens
from core.serialization.json_parsing import MAX_JSON_NESTING_DEPTH, parse_strict_json
from core.types.json import is_json_dict, is_json_list

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from core.types.json import JSONDict, JSONValue

__all__ = ("read_yaml_json_data", "write_yaml_json_data", "write_yaml_json_records")

_YAML_NUMBER_PATTERN = (
    r"[+-]?(?:0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+"
    r"|(?:[0-9][0-9_]*(?:\.[0-9_]*)?|\.[0-9_]+)(?:[eE][+-]?[0-9_]+)?"
    r"|\.(?:inf|nan))"
)
_YAML_WRITE_BYTES = 64 * 1024


@dataclass(slots=True)
class _YamlRecords:
    parser: CSafeLoader
    checkpoint: Callable[[], None]
    remaining: int

    def read_event(self) -> Event:
        self.checkpoint()
        self.remaining -= 1
        if self.remaining < 0:
            raise PayloadTooLargeError("The YAML document exceeds its event limit.")
        event = self.parser.get_event()
        if event is None:
            raise ValidationError("The YAML document ended unexpectedly.")
        if isinstance(event, AliasEvent) or (
            isinstance(event, ScalarEvent | MappingStartEvent | SequenceStartEvent)
            and (event.anchor is not None or event.tag is not None)
        ):
            raise ValidationError("YAML anchors, aliases and explicit tags are unsupported.")
        return event

    def node(self, event: Event, depth: int) -> JSONValue:
        if depth > MAX_JSON_NESTING_DEPTH:
            raise PayloadTooLargeError("The YAML document exceeds its nesting limit.")
        if isinstance(event, ScalarEvent):
            return _scalar(event)
        if isinstance(event, SequenceStartEvent):
            values: list[JSONValue] = []
            while not isinstance(item := self.read_event(), SequenceEndEvent):
                values.append(self.node(item, depth + 1))
            return values
        if isinstance(event, MappingStartEvent):
            mapping: JSONDict = {}
            while not isinstance(key := self.read_event(), MappingEndEvent):
                if not isinstance(key, ScalarEvent) or not isinstance(
                    key_value := _scalar(key), str
                ):
                    raise ValidationError("YAML mappings require string keys.")
                if key_value == "<<" and key.style is None:
                    raise ValidationError("YAML merge keys are unsupported.")
                if key_value in mapping:
                    raise ValidationError("YAML mapping keys must be unique.")
                mapping[key_value] = self.node(self.read_event(), depth + 1)
            return mapping
        raise ValidationError("The YAML document contains an unsupported value.")


def _scalar(event: ScalarEvent) -> JSONValue:
    text = event.value
    if not isinstance(text, str):
        raise ValidationError("The YAML stream contains an invalid scalar.")
    if event.style:
        return text
    lower = text.lower()
    if lower in ("null", "~", ""):
        return None
    if lower in ("true", "false"):
        return lower == "true"
    if re.fullmatch(_YAML_NUMBER_PATTERN, lower) is not None:
        try:
            return parse_strict_json(text, preserve_decimal_tokens=True)
        except ValueError as error:
            raise ValidationError(
                "Use finite JSON number notation or quote the YAML value explicitly."
            ) from error
    return text


def read_yaml_json_data(
    source: bytes, *, checkpoint: Callable[[], None], maximum_events: int
) -> JSONValue:
    try:
        parser = CSafeLoader(source.decode("utf-8-sig"))
    except (UnicodeError, YAMLError) as error:
        raise ValidationError("The source is not valid UTF-8 YAML.") from error
    try:
        events = _YamlRecords(parser, checkpoint, maximum_events)
        if not isinstance(events.read_event(), StreamStartEvent):
            raise ValidationError("The YAML stream is invalid.")
        start = events.read_event()
        if not isinstance(start, DocumentStartEvent) or start.version not in (None, (1, 2)):
            raise ValidationError("Supply one YAML 1.2 document.")
        value = events.node(events.read_event(), 0)
        if not isinstance(events.read_event(), DocumentEndEvent) or not isinstance(
            events.read_event(), StreamEndEvent
        ):
            raise ValidationError("Supply one YAML 1.2 document.")
        return value
    except YAMLError as error:
        raise ValidationError("The source is not valid UTF-8 YAML.") from error
    finally:
        parser.dispose()


@dataclass(slots=True)
class _YamlOutput:
    write_bytes: Callable[[bytes], int | None]
    buffer: bytearray = field(default_factory=bytearray, init=False)

    def write(self, text: str) -> int:
        encoded = memoryview(text.encode("utf-8"))
        offset = 0
        while offset < len(encoded):
            end = min(offset + _YAML_WRITE_BYTES - len(self.buffer), len(encoded))
            self.buffer.extend(encoded[offset:end])
            if len(self.buffer) == _YAML_WRITE_BYTES:
                self.flush()
            offset = end
        return len(text)

    def flush(self) -> None:
        if self.buffer:
            self.write_bytes(bytes(self.buffer))
            self.buffer.clear()


def _node_events(value: JSONValue, checkpoint: Callable[[], None]) -> Iterator[Event]:
    checkpoint()
    if is_json_dict(value):
        yield MappingStartEvent(None, None, True)
        for key, item in value.items():
            yield ScalarEvent(None, None, (True, True), key, style='"')
            yield from _node_events(item, checkpoint)
        yield MappingEndEvent()
    elif is_json_list(value):
        yield from _sequence_events(iter(value), checkpoint)
    elif isinstance(value, str):
        yield ScalarEvent(None, None, (True, True), value, style='"')
    else:
        yield ScalarEvent(
            None, None, (True, False), serialize_json_preserving_decimal_tokens(value)
        )


def _sequence_events(
    records: Iterator[JSONValue], checkpoint: Callable[[], None]
) -> Iterator[Event]:
    yield SequenceStartEvent(None, None, True)
    for record in records:
        yield from _node_events(record, checkpoint)
    yield SequenceEndEvent()


def _document_events(events: Iterator[Event]) -> Iterator[Event]:
    yield StreamStartEvent()
    yield DocumentStartEvent()
    yield from events
    yield DocumentEndEvent()
    yield StreamEndEvent()


def _write_events(events: Iterator[Event], write: Callable[[bytes], int | None]) -> None:
    output = _YamlOutput(write)
    emitter = Emitter(output, allow_unicode=True)
    try:
        for event in _document_events(events):
            emitter.emit(event)
        output.flush()
    finally:
        emitter.dispose()


def write_yaml_json_data(
    value: JSONValue, write: Callable[[bytes], int | None], checkpoint: Callable[[], None]
) -> None:
    _write_events(_node_events(value, checkpoint), write)


def write_yaml_json_records(
    records: Iterator[JSONValue],
    write: Callable[[bytes], int | None],
    checkpoint: Callable[[], None],
) -> None:
    _write_events(_sequence_events(records, checkpoint), write)
