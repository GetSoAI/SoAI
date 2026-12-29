/* SoAI - Shared throughput recorder history, trend, scale and number formatting [frontend/assets/ts/core/ui/icons/throughputrecorder/series.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { formatInvariantNumber } from '@core/localization/public.ts';
import { RECORDER_COMPACT_FROM, RECORDER_DIGITS_FIT, RECORDER_HISTORY, RECORDER_LIVE_LIMIT, RECORDER_NEWEST, RECORDER_SCALE_STEPS, RECORDER_TREND_PERIOD } from '@core/ui/icons/throughputrecorder/config.ts';
import type { RecorderReading, ThroughputRecorderHistory } from '@core/ui/icons/throughputrecorder/types.ts';

interface RecorderPeak {
    peak: number;
    index: number;
}

const TREND_WEIGHT = 2 / (RECORDER_TREND_PERIOD + 1);
const NARROW_CHARACTERS = new Set([',', '.']);

const sanitizeRecorderReading = (value: number | null | undefined): RecorderReading => (typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null);

const createThroughputRecorderHistory = (keys: readonly string[]): ThroughputRecorderHistory => ({
    series: new Map(keys.map((key): [string, RecorderReading[]] => [key, new Array<RecorderReading>(RECORDER_NEWEST).fill(null)])),
    step: null,
    clearedBefore: RECORDER_NEWEST,
    dropped: 0
});

const resolveHistoryLength = (history: ThroughputRecorderHistory): number => {
    for (const values of history.series.values()) return values.length;
    return 0;
};

const recordThroughputRecorderHistory = (history: ThroughputRecorderHistory, readings: ReadonlyMap<string, number | null>, step: number): void => {
    if (history.step !== null && step <= history.step) return;
    const skipped = history.step === null ? 0 : Math.min(RECORDER_HISTORY, step - history.step - 1);
    history.step = step;
    for (const [key, values] of history.series) {
        for (let gap = 0; gap < skipped; gap += 1) values.push(null);
        values.push(sanitizeRecorderReading(readings.get(key)));
    }
    const excess = resolveHistoryLength(history) - RECORDER_LIVE_LIMIT;
    if (excess <= 0) return;
    for (const values of history.series.values()) values.splice(0, excess);
    history.clearedBefore = Math.max(0, history.clearedBefore - excess);
    history.dropped += excess;
};

const clearThroughputRecorderHistory = (history: ThroughputRecorderHistory): void => {
    history.clearedBefore = resolveHistoryLength(history);
};

const resolveRecorderTrend = (values: readonly RecorderReading[], clearedBefore: number): RecorderReading[] => {
    let current: RecorderReading = null;
    return values.map((value, index) => {
        const reading = index < clearedBefore ? null : value;
        current = reading === null ? null : current === null ? reading : current + TREND_WEIGHT * (reading - current);
        return current;
    });
};

const isWholeLabel = (value: number): boolean => value < 1 || Number.isInteger(value);

const resolveRecorderScale = (value: number, floor: number): number => {
    if (!(value > floor)) return floor;
    const power = 10 ** Math.floor(Math.log10(value));
    for (const factor of RECORDER_SCALE_STEPS) {
        const candidate = Number((factor * power).toPrecision(6));
        if (candidate >= value && isWholeLabel(candidate) && isWholeLabel(candidate / 2)) return candidate;
    }
    return Number((10 * power).toPrecision(6));
};

const findRecorderPeak = (values: readonly RecorderReading[], start: number, clearedBefore: number): RecorderPeak => {
    const found = { peak: 0, index: -1 };
    const end = Math.min(values.length, start + RECORDER_HISTORY);
    for (let index = Math.max(start, clearedBefore); index < end; index += 1) {
        const value = values[index];
        if (typeof value === 'number' && value > 0 && value >= found.peak) {
            found.peak = value;
            found.index = index;
        }
    }
    return found;
};

const formatRecorderRate = (value: number, decimals: number): string => {
    if (value >= RECORDER_COMPACT_FROM) return formatInvariantNumber(value, { notation: 'compact', maximumFractionDigits: 0 });
    const rounded = Number(value.toFixed(decimals));
    const fraction = decimals > 0 && rounded > 0 && rounded < 1 ? decimals : 0;
    return formatInvariantNumber(value, { minimumFractionDigits: fraction, maximumFractionDigits: fraction });
};

const formatRecorderLevel = (value: number): string => (value >= RECORDER_COMPACT_FROM ? formatInvariantNumber(value, { notation: 'compact', maximumFractionDigits: 0 }) : formatInvariantNumber(value, { maximumFractionDigits: 1 }));

const resolveRecorderDigitsFit = (text: string): number => {
    let width = 0;
    for (const character of text) width += NARROW_CHARACTERS.has(character) ? 0.27 : 0.58;
    return Math.min(1, RECORDER_DIGITS_FIT / width);
};

export { clearThroughputRecorderHistory, createThroughputRecorderHistory, findRecorderPeak, formatRecorderLevel, formatRecorderRate, recordThroughputRecorderHistory, resolveHistoryLength, resolveRecorderDigitsFit, resolveRecorderScale, resolveRecorderTrend };
