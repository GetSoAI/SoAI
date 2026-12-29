"""SoAI - Synthesis from built-in voice recordings [backend/core/media/built_in_speech_rendering.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections import Counter
from io import BytesIO
from itertools import chain
from math import log
from typing import TYPE_CHECKING
from wave import Wave_write

from numpy import arange, argmax, float32, int16, linspace, maximum, sqrt, zeros
from numpy.lib.stride_tricks import sliding_window_view

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import StateError
from core.media.audio_encoding import encode_pcm_audio
from core.media.built_in_speech_request import (
    SPEECH_SAMPLE_RATE,
    build_built_in_speech_size_error,
)
from core.media.english_speech_lexicon import english_pronunciation_lexicon
from core.media.speech_errors import build_speech_request_error
from core.media.speech_recording_assets import (
    MAXIMUM_RECORDED_WORD_GROUP,
    RECORDING_SAMPLE_RATE,
    RECORDING_SILENCE,
)
from core.media.speech_sound_selection import (
    VOWEL_SOUNDS,
    SpeechSpan,
    select_speech_sounds,
    word_sounds,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from threading import Event

    from numpy.typing import NDArray

    from core.concurrency.deadlines import MonotonicDeadline
    from core.media.built_in_speech_request import PreparedBuiltInSpeech, SpeechPhrase
    from core.media.speech_recording_assets import RecordingWords, SpeechRecordings
    from core.media.speech_sound_selection import SpeechSound

__all__ = ("encode_built_in_speech", "render_built_in_speech")

_MAXIMUM_SOURCE_FRAMES = RECORDING_SAMPLE_RATE * 60 * 26
_MAXIMUM_SPLICE_FRAMES = 124


def _recorded_word_parts(
    word: str, recordings: Mapping[tuple[str, ...], tuple[RecordingWords, ...]]
) -> tuple[str, ...]:
    written = word.lower()
    if len(written) < 6 or (written,) in recordings:
        return (word,)
    lexicon = english_pronunciation_lexicon()
    pronunciation = lexicon.get(written)
    if pronunciation is None:
        return (word,)
    sounds = tuple(phone.rstrip("012") for phone in pronunciation)
    for boundary in range(3, len(written) - 2):
        first, second = written[:boundary], written[boundary:]
        if (first,) not in recordings or (second,) not in recordings:
            continue
        first_pronunciation, second_pronunciation = lexicon.get(first), lexicon.get(second)
        if first_pronunciation and second_pronunciation:
            parts = (*first_pronunciation, *second_pronunciation)
            if sounds == tuple(phone.rstrip("012") for phone in parts):
                return first, second
    return (word,)


def _word_recordings(
    phrase: SpeechPhrase,
    recordings: SpeechRecordings,
    usage: Counter[tuple[int, int]],
    cancellation: Event,
    deadline: MonotonicDeadline,
) -> list[RecordingWords | tuple[SpeechSound, ...]]:
    recorded_words = recordings.index.words
    words = tuple(
        part for word in phrase.words for part in _recorded_word_parts(word, recorded_words)
    )
    written = tuple(word.lower() for word in words)
    phones = tuple(word_sounds(word) for word in words)
    size = len(written)
    steps: list[tuple[int, RecordingWords | None]] = [(size, None)] * size
    costs = [0.0] * (size + 1)
    for position in range(size - 1, -1, -1):
        check_cancellation_deadline(cancellation, deadline, operation="recorded speech selection")
        preceding = (
            phones[position - 1][-1].name
            if position and phones[position - 1]
            else RECORDING_SILENCE
        )
        target_pitch = recordings.index.speaking_pitch + 0.06 - 0.14 * position / size
        steps[position] = (position + 1, None)
        costs[position] = costs[position + 1] + 1.35
        for width in range(1, min(size - position, MAXIMUM_RECORDED_WORD_GROUP) + 1):
            end = position + width
            candidates = recorded_words.get(written[position:end])
            if not candidates:
                continue
            following = phones[end][0].name if end < size and phones[end] else RECORDING_SILENCE
            lengths = sorted(candidate.end - candidate.start for candidate in candidates)
            median = lengths[len(lengths) // 2]
            for candidate in candidates:
                duration_cost = 0.65 * abs(log((candidate.end - candidate.start) / median))
                context_cost = 0.22 * (
                    (candidate.preceding != preceding) + (candidate.following != following)
                )
                repeat_cost = 0.07 * min(usage[candidate.recording, candidate.start], 5)
                level_cost = 0.16 * abs(log(max(candidate.level, 0.013) / 0.078))
                pitch_cost = 0.34 * abs(candidate.pitch - target_pitch) if candidate.pitch else 0
                cost = costs[end] + 0.25 + duration_cost + context_cost
                cost += repeat_cost + level_cost + pitch_cost
                if cost < costs[position]:
                    costs[position] = cost
                    steps[position] = (end, candidate)
    chosen: list[RecordingWords | tuple[SpeechSound, ...]] = []
    position = 0
    while position < size:
        end, recording = steps[position]
        if recording is None:
            chosen.append(phones[position])
        else:
            usage[recording.recording, recording.start] += 1
            chosen.append(recording)
        position = end
    return chosen


def _phrase_spans(
    phrase: SpeechPhrase,
    recordings: SpeechRecordings,
    usage: Counter[tuple[int, int]],
    cancellation: Event,
    deadline: MonotonicDeadline,
) -> list[SpeechSpan]:
    words = _word_recordings(phrase, recordings, usage, cancellation, deadline)
    spans: list[SpeechSpan] = []
    unrecorded: list[SpeechSound] = []
    preceding = RECORDING_SILENCE
    for word in chain(words, (None,)):
        if isinstance(word, tuple):
            unrecorded.extend(word)
            continue
        if unrecorded:
            spans.extend(
                select_speech_sounds(
                    tuple(unrecorded),
                    recordings.index,
                    cancellation,
                    deadline,
                    preceding=preceding,
                    following=word.onset if word is not None else RECORDING_SILENCE,
                )
            )
            unrecorded.clear()
        if word is not None:
            spans.append(SpeechSpan(word.recording, word.start, word.end, word.onset))
            preceding = word.release
    merged: list[SpeechSpan] = []
    for span in spans:
        if merged and merged[-1].recording == span.recording and merged[-1].end == span.start:
            previous = merged[-1]
            merged[-1] = SpeechSpan(span.recording, previous.start, span.end, previous.onset)
        else:
            merged.append(span)
    return merged


def _aligned_prefix(source: NDArray[int16], preceding: NDArray[int16]) -> NDArray[int16]:
    past = preceding.astype(float32)
    strength = float(past @ past)
    if strength < len(past) * 28_000:
        return source
    search = min(len(source) - len(past), 56)
    samples = source[: len(past) + search].astype(float32)
    windows = sliding_window_view(samples, len(past))
    norms = sqrt((windows * windows).sum(axis=1) * strength)
    similarity = (windows @ past) / maximum(norms, 1)
    chosen = int(argmax(similarity - arange(len(similarity)) * 0.002))
    if similarity[chosen] > max(0.57, similarity[0] + 0.12):
        return source[chosen:]
    return source


def _append_span(
    samples: NDArray[int16],
    output: NDArray[int16],
    span: SpeechSpan,
    offset: int,
    has_preceding_sound: bool,
) -> int:
    voiced = span.onset in VOWEL_SOUNDS or span.onset in ("L", "M", "N", "NG", "R", "W", "Y")
    width = _MAXIMUM_SPLICE_FRAMES if voiced else 64
    start = max(0, span.start - width // 2)
    end = min(len(samples), span.end + width // 2)
    source = samples[start:end]
    overlap = min(width, len(source) // 4, offset) if has_preceding_sound else 0
    if overlap:
        trailing = output[offset - overlap : offset]
        if voiced:
            source = _aligned_prefix(source, trailing)
        ramp = linspace(0, 1, overlap, dtype=float32)
        ramp = ramp * ramp * (3 - 2 * ramp)
        output[offset - overlap : offset] = (
            output[offset - overlap : offset] * (1 - ramp) + source[:overlap] * ramp
        )
    else:
        fade = min(72, len(source) // 4)
        output[offset : offset + fade] = source[:fade] * linspace(0, 1, fade, dtype=float32)
        offset += fade
        source = source[fade:]
    end_offset = offset + len(source) - overlap
    output[offset:end_offset] = source[overlap:]
    return end_offset


def render_built_in_speech(
    prepared: PreparedBuiltInSpeech,
    recordings: SpeechRecordings,
    cancellation: Event,
    deadline: MonotonicDeadline,
) -> bytes:
    usage: Counter[tuple[int, int]] = Counter()
    plan: list[tuple[list[SpeechSpan], int]] = []
    capacity = 0
    for phrase in prepared.phrases:
        spans = _phrase_spans(phrase, recordings, usage, cancellation, deadline)
        if spans:
            capacity += (
                sum(span.end - span.start + _MAXIMUM_SPLICE_FRAMES for span in spans)
                + phrase.pause_frames
            )
            if capacity > _MAXIMUM_SOURCE_FRAMES:
                raise build_built_in_speech_size_error()
            plan.append((spans, phrase.pause_frames))
    if not plan:
        raise build_speech_request_error(
            "Speech input must contain readable English text.", param="input"
        )
    output = zeros(capacity, dtype="<i2")
    offset = 0
    for spans, pause in plan:
        phrase_start = offset
        for span in spans:
            check_cancellation_deadline(
                cancellation, deadline, operation="recorded speech synthesis"
            )
            offset = _append_span(recordings.samples, output, span, offset, offset > phrase_start)
        fade = min(86, offset - phrase_start)
        output[offset - fade : offset] = output[offset - fade : offset] * linspace(
            1, 0, fade, dtype=float32
        )
        offset += pause
    return output[:offset].tobytes()


def _tempo_filters(tempo: float) -> list[str]:
    filters: list[str] = []
    while tempo > 2:
        filters.append("atempo=2")
        tempo /= 2
    while tempo < 0.5:
        filters.append("atempo=0.5")
        tempo *= 2
    filters.append(f"atempo={tempo:.12g}")
    return filters


async def encode_built_in_speech(
    pcm: bytes, prepared: PreparedBuiltInSpeech, deadline: MonotonicDeadline
) -> bytes:
    if not pcm or len(pcm) % 2:
        raise StateError("Built-in speech returned an invalid PCM recording.")
    output_bytes = prepared.output_frames * 2
    tempo = len(pcm) * SPEECH_SAMPLE_RATE / (output_bytes * RECORDING_SAMPLE_RATE)
    filters = [
        "volume=-1dB",
        *_tempo_filters(tempo),
        f"aresample={SPEECH_SAMPLE_RATE}",
        f"apad=whole_len={prepared.output_frames}",
        f"atrim=end_sample={prepared.output_frames}",
    ]
    converted = await encode_pcm_audio(
        pcm,
        input_options=("-f", "s16le", "-ar", str(RECORDING_SAMPLE_RATE), "-ac", "1"),
        output_options=("-af", ",".join(filters)),
        expected_bytes=output_bytes,
        operation="Speech encoding",
        deadline=deadline,
    )
    if not prepared.wav:
        return converted
    with BytesIO() as output:
        with Wave_write(output) as writer:
            writer.setparams(
                (1, 2, SPEECH_SAMPLE_RATE, prepared.output_frames, "NONE", "not compressed")
            )
            writer.writeframesraw(converted)
        return output.getvalue()
