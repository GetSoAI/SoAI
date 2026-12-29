"""SoAI - Built-in speech recording assets [backend/core/media/speech_recording_assets.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import zlib
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from itertools import pairwise
from math import sqrt
from types import MappingProxyType
from typing import TYPE_CHECKING

from numpy import asarray, float32, frombuffer, maximum, median, std

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import StateError, ValidationError
from core.media.audio_encoding import encode_pcm_audio
from core.media.built_in_speech_catalog import built_in_speech_models
from core.media.english_speech_lexicon import ENGLISH_PHONEMES
from core.serialization.json_parsing import parse_json_value
from core.types.json_value import require_json_dict

if TYPE_CHECKING:
    from importlib.resources.abc import Traversable

    from numpy import int16
    from numpy.typing import NDArray

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.types.json import JSONValue

__all__ = (
    "MAXIMUM_RECORDED_WORD_GROUP",
    "RECORDING_SAMPLE_RATE",
    "RECORDING_SILENCE",
    "RecordingPhone",
    "RecordingTransition",
    "RecordingWords",
    "SpeechRecordingIndex",
    "SpeechRecordings",
    "load_speech_recordings",
)

RECORDING_SAMPLE_RATE = 16_000
RECORDING_SILENCE = "PAUSE"
_MINIMUM_STRESSED_LETTER_FRAMES = RECORDING_SAMPLE_RATE * 15 // 100
_MAXIMUM_RECORDING_FRAMES = RECORDING_SAMPLE_RATE * 3_600
_MAXIMUM_AUDIO_ASSET_BYTES = 16 * 1024 * 1024
_MAXIMUM_EXPANDED_INDEX_BYTES = 14 * 1024 * 1024
_MAXIMUM_INDEX_ASSET_BYTES = 3 * 1024 * 1024
MAXIMUM_RECORDED_WORD_GROUP = 5


@dataclass(frozen=True, slots=True)
class RecordingPhone:
    recording: int
    start: int
    center: int
    end: int
    phoneme: str
    word: str
    feature_index: int


@dataclass(frozen=True, slots=True)
class RecordingTransition:
    initial: RecordingPhone
    final: RecordingPhone
    preceding: str
    following: str


@dataclass(frozen=True, slots=True)
class RecordingWords:
    recording: int
    start: int
    end: int
    preceding: str
    following: str
    onset: str
    release: str
    level: float
    pitch: float


@dataclass(frozen=True, slots=True)
class SpeechRecordingIndex:
    frames: int
    phones: Mapping[str, tuple[RecordingPhone, ...]]
    transitions: Mapping[tuple[str, str], tuple[RecordingTransition, ...]]
    words: Mapping[tuple[str, ...], tuple[RecordingWords, ...]]
    acoustic_features: NDArray[float32]
    speaking_pitch: float


@dataclass(frozen=True, slots=True)
class SpeechRecordings:
    samples: NDArray[int16]
    index: SpeechRecordingIndex


def _asset_failure() -> StateError:
    return StateError("The built-in speech recordings are missing or damaged.")


def _read_asset(asset: Traversable, maximum_bytes: int) -> bytes:
    try:
        with asset.open("rb") as handle:
            data = handle.read(maximum_bytes + 1)
    except OSError as error:
        raise _asset_failure() from error
    if not data or len(data) > maximum_bytes:
        raise _asset_failure()
    return data


def _read_index_asset(asset: Traversable) -> dict[str, JSONValue]:
    encoded = _read_asset(asset, _MAXIMUM_INDEX_ASSET_BYTES)
    decompressor = zlib.decompressobj()
    try:
        data = decompressor.decompress(encoded, _MAXIMUM_EXPANDED_INDEX_BYTES + 1)
        if (
            len(data) > _MAXIMUM_EXPANDED_INDEX_BYTES
            or not decompressor.eof
            or decompressor.unused_data
        ):
            raise _asset_failure()
        return require_json_dict(
            parse_json_value(data, field="built-in speech recordings", max_depth=10),
            label="Built-in speech recordings",
        )
    except (ValidationError, zlib.error) as error:
        raise _asset_failure() from error


def _frame(value: JSONValue, limit: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= limit:
        raise _asset_failure()
    return value


def _phone_label(value: JSONValue) -> str:
    if not isinstance(value, str) or (value != RECORDING_SILENCE and value not in ENGLISH_PHONEMES):
        raise _asset_failure()
    return value


def _read_phone(
    row: JSONValue,
    recording: int,
    total_frames: int,
    features: list[list[float]],
) -> RecordingPhone:
    if not isinstance(row, list) or len(row) != 7:
        raise _asset_failure()
    first, midpoint, last, phoneme, word, coefficients, pitch = row
    start = _frame(first, total_frames)
    center = _frame(midpoint, total_frames)
    end = _frame(last, total_frames)
    if not start <= center <= end or start == end or not isinstance(word, str):
        raise _asset_failure()
    if not isinstance(coefficients, list) or len(coefficients) != 9:
        raise _asset_failure()
    numbers: list[float] = []
    for value in coefficients:
        if not isinstance(value, int) or isinstance(value, bool) or abs(value) > 10_000:
            raise _asset_failure()
        numbers.append(value / 10)
    frequency = _frame(pitch, 1_000) / 100
    feature_index = len(features)
    features.append([*numbers, frequency])
    return RecordingPhone(recording, start, center, end, _phone_label(phoneme), word, feature_index)


def _read_words(
    rows: list[JSONValue],
    recording: int,
    total_frames: int,
    index: dict[tuple[str, ...], list[RecordingWords]],
) -> None:
    spans: list[tuple[int, str, RecordingWords]] = []
    previous_end = 0
    previous_ordinal = -1
    for row in rows:
        if not isinstance(row, list) or len(row) != 10:
            raise _asset_failure()
        left, right, word, preceding, following, onset, release, level, ordinal, pitch = row
        start = _frame(left, total_frames)
        end = _frame(right, total_frames)
        position = _frame(ordinal, 512)
        if (
            previous_end > start
            or start >= end
            or position <= previous_ordinal
            or not isinstance(word, str)
            or not word
        ):
            raise _asset_failure()
        spans.append(
            (
                position,
                word,
                RecordingWords(
                    recording,
                    start,
                    end,
                    _phone_label(preceding),
                    _phone_label(following),
                    _phone_label(onset),
                    _phone_label(release),
                    _frame(level, 10_000) / 10_000,
                    _frame(pitch, 1_000) / 100,
                ),
            ),
        )
        previous_end = end
        previous_ordinal = position
    for position, (ordinal, _, first) in enumerate(spans):
        key: list[str] = []
        previous_end = first.start
        energy = 0.0
        pitches: list[float] = []
        for current_ordinal, word, span in spans[position : position + MAXIMUM_RECORDED_WORD_GROUP]:
            if (
                current_ordinal != ordinal + len(key)
                or span.start - previous_end > 800
                or span.end - first.start > RECORDING_SAMPLE_RATE * 2
            ):
                break
            key.append(word)
            previous_end = span.end
            energy += (span.end - span.start) * span.level**2
            if span.pitch:
                pitches.append(span.pitch)
            index[tuple(key)].append(
                RecordingWords(
                    recording,
                    first.start,
                    span.end,
                    first.preceding,
                    span.following,
                    first.onset,
                    span.release,
                    sqrt(energy / (span.end - first.start)),
                    sum(pitches) / len(pitches) if pitches else 0.0,
                )
            )


def _build_index(asset: Traversable) -> SpeechRecordingIndex:
    declaration = _read_index_asset(asset)
    total_frames = _frame(declaration.get("frames"), _MAXIMUM_RECORDING_FRAMES)
    utterances = declaration.get("utterances")
    if not total_frames or not isinstance(utterances, list) or not utterances:
        raise _asset_failure()
    phones: dict[str, list[RecordingPhone]] = defaultdict(list)
    transitions: dict[tuple[str, str], list[RecordingTransition]] = defaultdict(list)
    words: dict[tuple[str, ...], list[RecordingWords]] = defaultdict(list)
    features: list[list[float]] = []
    previous_end = 0
    for recording, utterance in enumerate(utterances):
        if not isinstance(utterance, list) or len(utterance) != 2:
            raise _asset_failure()
        phone_rows, word_rows = utterance
        if not isinstance(phone_rows, list) or not phone_rows or not isinstance(word_rows, list):
            raise _asset_failure()
        local_phones: list[RecordingPhone] = []
        for row in phone_rows:
            phone = _read_phone(row, recording, total_frames, features)
            if phone.start < previous_end:
                raise _asset_failure()
            local_phones.append(phone)
            previous_end = phone.end
            if phone.phoneme != RECORDING_SILENCE:
                phones[phone.phoneme].append(phone)
        _read_words(word_rows, recording, total_frames, words)
        for position, (initial, final) in enumerate(pairwise(local_phones)):
            if initial.phoneme == final.phoneme == RECORDING_SILENCE:
                continue
            preceding = local_phones[position - 1].phoneme if position else RECORDING_SILENCE
            following = (
                local_phones[position + 2].phoneme
                if position + 2 < len(local_phones)
                else RECORDING_SILENCE
            )
            transitions[initial.phoneme, final.phoneme].append(
                RecordingTransition(initial, final, preceding, following)
            )
    if not words or not transitions or set(phones) != ENGLISH_PHONEMES:
        raise _asset_failure()
    for candidate in words.get(("are",), []):
        if (
            candidate.onset == "AA"
            and candidate.release == "R"
            and candidate.end - candidate.start >= _MINIMUM_STRESSED_LETTER_FRAMES
        ):
            words[("r",)].append(candidate)
    feature_array = asarray(features, dtype=float32)
    cepstrum = feature_array[:, :9]
    cepstrum /= maximum(std(cepstrum, axis=0), 0.05)
    voiced = feature_array[feature_array[:, 9] > 0, 9]
    if voiced.size == 0:
        raise _asset_failure()
    feature_array.flags.writeable = False
    return SpeechRecordingIndex(
        total_frames,
        MappingProxyType({label: tuple(candidates) for label, candidates in phones.items()}),
        MappingProxyType({pair: tuple(candidates) for pair, candidates in transitions.items()}),
        MappingProxyType({phrase: tuple(candidates) for phrase, candidates in words.items()}),
        feature_array,
        float(median(voiced)),
    )


def _read_recording(voice_id: str) -> tuple[SpeechRecordingIndex, bytes]:
    if all(model.voice_id != voice_id for model in built_in_speech_models()):
        raise _asset_failure()
    assets = files("core.media").joinpath("speech_assets", "cmu_arctic")
    index = _build_index(assets.joinpath(f"{voice_id}.units.zlib"))
    return index, _read_asset(assets.joinpath(f"{voice_id}.opus"), _MAXIMUM_AUDIO_ASSET_BYTES)


async def load_speech_recordings(
    voice_id: str,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
) -> SpeechRecordings:
    index, compressed = await run_joined_thread_call(
        _read_recording,
        voice_id,
        task_name="load-speech-recordings",
        pool=pool,
        admission_deadline=deadline,
    )
    pcm = await encode_pcm_audio(
        compressed,
        output_options=("-vn", "-ac", "1", "-ar", str(RECORDING_SAMPLE_RATE)),
        expected_bytes=index.frames * 2,
        operation="Voice loading",
        deadline=deadline,
    )
    return SpeechRecordings(frombuffer(pcm, dtype="<i2"), index)
