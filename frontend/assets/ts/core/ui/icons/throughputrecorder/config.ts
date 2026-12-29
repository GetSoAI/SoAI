/* SoAI - Shared throughput recorder geometry, timing and scale [frontend/assets/ts/core/ui/icons/throughputrecorder/config.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { RecorderSpan } from '@core/ui/icons/throughputrecorder/types.ts';

const RECORDER_HISTORY = 56;
const RECORDER_NEWEST = RECORDER_HISTORY - 1;
const RECORDER_LIVE_LIMIT = RECORDER_HISTORY * 4;
const RECORDER_VIEW = 200;
const RECORDER_CENTER = RECORDER_VIEW / 2;
const RECORDER_ARC = { start: -150, sweep: 300 };
const RECORDER_STEP_DEGREES = RECORDER_ARC.sweep / RECORDER_NEWEST;
const RECORDER_RING = { inner: 58, span: 30, barWidth: 3.1 };
const RECORDER_TICKS: { every: number; majorEvery: number; minor: RecorderSpan; major: RecorderSpan; minorWidth: number; majorWidth: number } = { every: 5, majorEvery: 15, minor: [92.6, 95], major: [91.6, 95], minorWidth: 0.7, majorWidth: 1.1 };
const RECORDER_LABELS: Readonly<Record<'edge' | 'middle' | 'top', RecorderSpan>> = { edge: [66.4, 170.1], middle: [125.3, 158.5], top: [132, 170.1] };

const RECORDER_MARKS = {
    hollowWidth: 1.5,
    peakGap: 4.6,
    peakRadius: 1.25,
    headRadius: 2.5,
    headHalo: 4.7,
    headGlow: 5,
    zeroGrowth: 3,
    trendCasing: 3,
    trendLine: 1.2,
    trendMarker: 1.85,
    trendMarkerCasing: 2.9,
    trendMarkerStroke: 0.9
};

const RECORDER_FADE = { inspectBars: 0.62, inspectTrend: 0.45, inspectPeak: 0.5, trendCasing: 0.55, trendLine: 0.78, trendMarkerCasing: 0.7, trendMarker: 0.85 };

const RECORDER_TIMING = { move: 280, shrink: 560, morph: 380, sweep: 820, highlight: 200, knob: 780, knobGlow: 900 };
const RECORDER_SWEEP = { spread: 1.2, labelDelay: 0.55, scrollLimit: 3, settledGhost: 0.02 };
const RECORDER_EASING = { knob: 'cubic-bezier(0.3, 0.7, 0.3, 1)', glow: 'ease-out' };
const RECORDER_PAUSE_ICON = { size: 12, stroke: 2.8 };
const RECORDER_HIT = { inner: 0.24, outer: 0.56 };
const RECORDER_SCALE_STEPS: readonly number[] = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10];
const RECORDER_TREND_PERIOD = 10;
const RECORDER_DIGITS_FIT = 2.84;
const RECORDER_COMPACT_FROM = 9999.5;
const RECORDER_KEYS = { step: 1, page: 10 };

export { RECORDER_ARC, RECORDER_CENTER, RECORDER_COMPACT_FROM, RECORDER_DIGITS_FIT, RECORDER_EASING, RECORDER_FADE, RECORDER_HISTORY, RECORDER_HIT, RECORDER_KEYS, RECORDER_LABELS, RECORDER_LIVE_LIMIT, RECORDER_MARKS, RECORDER_NEWEST, RECORDER_PAUSE_ICON, RECORDER_RING, RECORDER_SCALE_STEPS, RECORDER_STEP_DEGREES, RECORDER_SWEEP, RECORDER_TICKS, RECORDER_TIMING, RECORDER_TREND_PERIOD, RECORDER_VIEW };
