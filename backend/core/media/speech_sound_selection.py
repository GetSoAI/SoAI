"""SoAI - Selection of overlapping recorded speech sounds [backend/core/media/speech_sound_selection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from heapq import nsmallest
from itertools import pairwise
from math import log
from typing import TYPE_CHECKING

from numpy import absolute, arange, argmin, asarray, float32, mean, minimum, where

from core.concurrency.cancellation import check_cancellation_deadline
from core.media.english_speech_pronunciation import english_word_phones
from core.media.speech_recording_assets import RECORDING_SILENCE

if TYPE_CHECKING:
    from threading import Event

    from numpy import intp
    from numpy.typing import NDArray

    from core.concurrency.deadlines import MonotonicDeadline
    from core.media.speech_recording_assets import (
        RecordingPhone,
        RecordingTransition,
        SpeechRecordingIndex,
    )

__all__ = ("SpeechSound", "SpeechSpan", "select_speech_sounds", "word_sounds")

VOWEL_SOUNDS = frozenset(
    (
        "AA",
        "AE",
        "AH",
        "AO",
        "AW",
        "AY",
        "EH",
        "ER",
        "EY",
        "IH",
        "IY",
        "OW",
        "OY",
        "UH",
        "UW",
    )
)
_LONG_VOWELS = frozenset(
    (
        "AA",
        "AO",
        "AW",
        "AY",
        "ER",
        "EY",
        "IY",
        "OW",
        "OY",
        "UW",
    )
)
_FRICTION_SOUNDS = frozenset(
    (
        "CH",
        "F",
        "HH",
        "S",
        "SH",
        "TH",
        "Z",
        "ZH",
    )
)
_RELEASE_SOUNDS = frozenset(
    (
        "B",
        "CH",
        "D",
        "G",
        "HH",
        "JH",
        "K",
        "P",
        "T",
    )
)
_MAX_CANDIDATES = 18
_GLIDING_VOWELS = frozenset(("AW", "AY", "EY", "OW", "OY"))


@dataclass(frozen=True, slots=True)
class SpeechSpan:
    recording: int
    start: int
    end: int
    onset: str = ""


@dataclass(frozen=True, slots=True)
class SpeechSound:
    name: str
    stress: int
    word: str


@dataclass(frozen=True, slots=True)
class _Candidate:
    spans: tuple[SpeechSpan, ...]
    first_feature: int
    last_feature: int
    cost: float
    transition: RecordingTransition | None = None


def word_sounds(word: str) -> tuple[SpeechSound, ...]:
    return tuple(
        SpeechSound(
            phone.rstrip("012"),
            int(phone[-1]) if phone[-1].isdigit() else -1,
            word.lower(),
        )
        for phone in english_word_phones(word)
    )


def _duration(sound: SpeechSound) -> int:
    if sound.name == RECORDING_SILENCE:
        return 400
    if sound.name in VOWEL_SOUNDS:
        if sound.stress == 0:
            return 835
        return 1510 if sound.name in _LONG_VOWELS else 1200
    if sound.name in _FRICTION_SOUNDS:
        return 1040
    return 725 if sound.name in _RELEASE_SOUNDS else 890


def _phonetic_distance(target: str, observed: str) -> float:
    if target == observed:
        return 0.0
    if RECORDING_SILENCE in (target, observed):
        return 0.45
    return 0.18 if (target in VOWEL_SOUNDS) == (observed in VOWEL_SOUNDS) else 0.34


def _phone_duration_distance(expected_frames: int, phone: RecordingPhone) -> float:
    return abs(log((phone.end - phone.start) / expected_frames))


def _transition_candidates(
    index: SpeechRecordingIndex,
    before: SpeechSound,
    left: SpeechSound,
    right: SpeechSound,
    after: SpeechSound,
    left_is_recorded: bool,
    right_is_recorded: bool,
    previous: tuple[_Candidate, ...],
) -> tuple[_Candidate, ...]:
    expected_frames = (_duration(left) + _duration(right)) / 2

    def estimate(transition: RecordingTransition) -> float:
        frames = transition.final.center - transition.initial.center
        cost = 0.52 * abs(log(frames / expected_frames))
        cost += _phonetic_distance(before.name, transition.preceding)
        cost += _phonetic_distance(after.name, transition.following)
        if left.word and left.word == transition.initial.word:
            cost -= 0.32
        if right.word and right.word == transition.final.word:
            cost -= 0.32
        target_boundary = left.word != right.word
        actual_boundary = transition.initial.word != transition.final.word
        if target_boundary != actual_boundary:
            cost += 0.24
        return cost

    transitions = index.transitions.get((left.name, right.name), ())
    if transitions:
        continuations = {(item.spans[-1].recording, item.spans[-1].end) for item in previous}

        def shortlist_cost(transition: RecordingTransition) -> float:
            start = (transition.initial.recording, transition.initial.center)
            continuity = 0.38 if start in continuations else 0.0
            return estimate(transition) - continuity

        return tuple(
            _Candidate(
                (
                    SpeechSpan(
                        unit.initial.recording,
                        unit.initial.end if left_is_recorded else unit.initial.center,
                        unit.final.start if right_is_recorded else unit.final.center,
                        right.name if left_is_recorded else left.name,
                    ),
                ),
                unit.initial.feature_index,
                unit.final.feature_index,
                estimate(unit),
                unit,
            )
            for unit in nsmallest(_MAX_CANDIDATES, transitions, key=shortlist_cost)
        )

    parts: list[SpeechSpan] = []
    features: list[int] = []
    for sound, first_half in ((left, False), (right, True)):
        recorded = right_is_recorded if first_half else left_is_recorded
        if recorded or sound.name == RECORDING_SILENCE:
            continue
        expected_duration = _duration(sound)
        donor = min(
            index.phones[sound.name],
            key=partial(_phone_duration_distance, expected_duration),
        )
        start = donor.start if first_half else donor.center
        end = donor.center if first_half else donor.end
        parts.append(SpeechSpan(donor.recording, start, end, sound.name))
        features.append(donor.feature_index)
    return (_Candidate(tuple(parts), features[0], features[-1], 1.25),)


def _advance_candidates(
    candidates: tuple[_Candidate, ...],
    previous: tuple[_Candidate, ...],
    previous_costs: NDArray[float32],
    features: NDArray[float32],
    gliding: bool,
) -> tuple[NDArray[float32], NDArray[intp]]:
    exits = features[[candidate.last_feature for candidate in previous]]
    entries = features[[candidate.first_feature for candidate in candidates]]
    difference = minimum(absolute(exits[:, None] - entries[None, :]), 4.0)
    spectral_cost = difference[:, :, 0] * 0.22 + mean(difference[:, :, 1:9], axis=2) * 0.46
    voiced = (exits[:, None, 9] > 0) & (entries[None, :, 9] > 0)
    pitch_mismatch = (exits[:, None, 9] > 0) != (entries[None, :, 9] > 0)
    pitch_cost = where(voiced, difference[:, :, 9] * 0.35, 0.18 * pitch_mismatch)
    previous_records = asarray([candidate.spans[-1].recording for candidate in previous])
    current_records = asarray([candidate.spans[0].recording for candidate in candidates])
    previous_ends = asarray([candidate.spans[-1].end for candidate in previous])
    current_starts = asarray([candidate.spans[0].start for candidate in candidates])
    continuous = (previous_records[:, None] == current_records[None, :]) & (
        previous_ends[:, None] == current_starts[None, :]
    )
    splice_cost = 0.94 if gliding else 0.58
    edges = previous_costs[:, None] + where(
        continuous, -0.36, splice_cost + spectral_cost + pitch_cost
    )
    chosen = argmin(edges, axis=0)
    next_costs = asarray([candidate.cost for candidate in candidates], dtype=float32)
    next_costs += edges[chosen, arange(len(candidates))]
    return next_costs, chosen


def select_speech_sounds(
    sounds: tuple[SpeechSound, ...],
    index: SpeechRecordingIndex,
    cancellation: Event,
    deadline: MonotonicDeadline,
    *,
    preceding: str = RECORDING_SILENCE,
    following: str = RECORDING_SILENCE,
) -> list[SpeechSpan]:
    if not sounds:
        return []
    silence = SpeechSound(RECORDING_SILENCE, 0, "")
    target = (SpeechSound(preceding, 0, ""), *sounds, SpeechSound(following, 0, ""))
    trace: list[tuple[tuple[_Candidate, ...], NDArray[intp] | None]] = []
    previous: tuple[_Candidate, ...] = ()
    costs = asarray([], dtype=float32)
    for position, (left, right) in enumerate(pairwise(target)):
        check_cancellation_deadline(cancellation, deadline, operation="recorded speech selection")
        before = target[position - 1] if position else silence
        after = target[position + 2] if position + 2 < len(target) else silence
        candidates = _transition_candidates(
            index,
            before,
            left,
            right,
            after,
            position == 0 and preceding != RECORDING_SILENCE,
            position + 2 == len(target) and following != RECORDING_SILENCE,
            previous,
        )
        if previous:
            costs, chosen = _advance_candidates(
                candidates, previous, costs, index.acoustic_features, left.name in _GLIDING_VOWELS
            )
            trace.append((candidates, chosen))
        else:
            costs = asarray([candidate.cost for candidate in candidates], dtype=float32)
            trace.append((candidates, None))
        previous = candidates
    position = int(argmin(costs))
    selected: list[_Candidate] = []
    for candidates, predecessor in reversed(trace):
        selected.append(candidates[position])
        if predecessor is not None:
            position = int(predecessor[position])
    return _spans_preserving_glides(tuple(reversed(selected)))


def _spans_preserving_glides(selected: tuple[_Candidate, ...]) -> list[SpeechSpan]:
    spans: list[SpeechSpan] = []
    preceding: RecordingTransition | None = None
    for candidate in selected:
        current = candidate.transition
        if preceding is not None and current is not None and spans:
            tail = spans[-1]
            head = candidate.spans[0]
            matches_cutpoints = (
                tail.end == preceding.final.center and head.start == current.initial.center
            )
            same_recording_join = tail.recording == head.recording and tail.end == head.start
            if (
                current.initial.phoneme in _GLIDING_VOWELS
                and preceding.final.phoneme == current.initial.phoneme
                and matches_cutpoints
                and not same_recording_join
                and current.initial.end < head.end
            ):
                spans[-1] = SpeechSpan(tail.recording, tail.start, preceding.final.end, tail.onset)
                spans.append(
                    SpeechSpan(head.recording, current.initial.end, head.end, current.final.phoneme)
                )
                preceding = current
                continue
        spans.extend(candidate.spans)
        preceding = current
    return spans
