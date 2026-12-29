/* SoAI - Shared throughput recorder animated scene model [frontend/assets/ts/core/ui/icons/throughputrecorder/scene.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { RECORDER_HISTORY, RECORDER_NEWEST, RECORDER_SWEEP } from '@core/ui/icons/throughputrecorder/config.ts';
import { createRecorderMotion } from '@core/ui/icons/throughputrecorder/motion.ts';
import { resolveRecorderTrend } from '@core/ui/icons/throughputrecorder/series.ts';
import type { RecorderBar, RecorderReading, RecorderScene, RecorderSpan, RecorderTrendPoint, ThroughputRecorderHistory } from '@core/ui/icons/throughputrecorder/types.ts';

interface RecorderTrendSample {
    offset: number;
    ratio: number | null;
}

const createRecorderScene = (history: ThroughputRecorderHistory, floor: number): RecorderScene => ({
    history,
    values: [],
    trend: [],
    position: createRecorderMotion(0),
    scale: createRecorderMotion(floor),
    ghost: createRecorderMotion(0),
    sweeping: false,
    drawnScale: floor,
    ghostLengths: new Float32Array(RECORDER_HISTORY),
    ghostTrend: new Float32Array(RECORDER_HISTORY)
});

const useRecorderValues = (scene: RecorderScene, values: readonly RecorderReading[]): void => {
    scene.values = values;
    scene.trend = resolveRecorderTrend(values, scene.history.clearedBefore);
};

const resolveRecorderLastStart = (scene: RecorderScene): number => Math.max(0, scene.values.length - RECORDER_HISTORY);

const readRecorderValue = (scene: RecorderScene, index: number): RecorderReading => (index >= 0 && index < scene.history.clearedBefore ? 0 : (scene.values[index] ?? null));

const resolveVisibleRange = (scene: RecorderScene): RecorderSpan => {
    const position = scene.position.value;
    return [Math.max(0, Math.floor(position)), Math.min(scene.values.length - 1, Math.ceil(position) + RECORDER_NEWEST)];
};

const resolvePresence = (scene: RecorderScene, index: number): number => {
    const offset = index - scene.position.value;
    if (offset <= -1 || offset >= RECORDER_HISTORY) return 0;
    return offset < 0 ? 1 + offset : offset > RECORDER_NEWEST ? RECORDER_HISTORY - offset : 1;
};

const fitRecorderScale = (scene: RecorderScene): void => {
    const [first, last] = resolveVisibleRange(scene);
    let scale = scene.scale.value;
    for (let index = first; index <= last; index += 1) {
        const value = readRecorderValue(scene, index);
        if (value) scale = Math.max(scale, value * resolvePresence(scene, index));
    }
    scene.drawnScale = scale;
};

const resolveGhostWeight = (scene: RecorderScene, slot: number): number => {
    if (!scene.sweeping) return scene.ghost.value;
    const lead = 1 - (RECORDER_NEWEST - slot) / RECORDER_NEWEST;
    return Math.min(1, Math.max(0, scene.ghost.value * (1 + RECORDER_SWEEP.spread) - RECORDER_SWEEP.spread * lead));
};

const isGhostSlot = (slot: number): boolean => slot >= 0 && slot <= RECORDER_NEWEST;

const resolveRecorderBar = (scene: RecorderScene, index: number, bar: RecorderBar): RecorderBar => {
    const value = readRecorderValue(scene, index);
    const offset = index - scene.position.value;
    const factor = resolvePresence(scene, index);
    let length = value ? Math.min(1, (value * factor) / scene.drawnScale) : 0;
    const slot = Math.round(offset);
    if (scene.ghost.value > 0 && isGhostSlot(slot)) length += ((scene.ghostLengths[slot] ?? 0) - length) * resolveGhostWeight(scene, slot);
    bar.index = index;
    bar.value = value;
    bar.slot = Math.min(offset, RECORDER_NEWEST);
    bar.length = length;
    bar.factor = factor;
    return bar;
};

const resolveTrendSample = (scene: RecorderScene, index: number): RecorderTrendSample => {
    const value = scene.trend[index] ?? null;
    const offset = index - scene.position.value;
    let ratio = value === null ? null : Math.min(1, value / scene.drawnScale);
    const slot = Math.round(offset);
    if (scene.ghost.value <= 0 || !isGhostSlot(slot)) return { offset, ratio };
    const before = scene.ghostTrend[slot] ?? Number.NaN;
    if (Number.isNaN(before)) return { offset, ratio };
    const weight = resolveGhostWeight(scene, slot);
    if (ratio !== null) ratio += (before - ratio) * weight;
    else if (scene.sweeping && weight > 0) ratio = before * weight;
    return { offset, ratio };
};

const interpolateTrend = (from: RecorderTrendPoint, to: RecorderTrendPoint, offset: number): RecorderTrendPoint => ({ offset, ratio: from.ratio + ((to.ratio - from.ratio) * (offset - from.offset)) / (to.offset - from.offset) });

const resolveRecorderTrendRuns = (scene: RecorderScene): RecorderTrendPoint[][] => {
    const position = scene.position.value;
    const last = Math.min(scene.trend.length - 1, Math.ceil(position) + RECORDER_HISTORY);
    const runs: RecorderTrendPoint[][] = [];
    let run: RecorderTrendPoint[] = [];
    let previous: RecorderTrendPoint | null = null;
    for (let index = Math.max(0, Math.floor(position)); index <= last; index += 1) {
        const sample = resolveTrendSample(scene, index);
        if (sample.ratio === null) {
            if (run.length > 1) runs.push(run);
            run = [];
            previous = null;
            continue;
        }
        const point = { offset: sample.offset, ratio: sample.ratio };
        if (previous && previous.offset < 0 && point.offset > 0) run.push(interpolateTrend(previous, point, 0));
        if (point.offset > RECORDER_NEWEST) {
            if (previous && previous.offset < RECORDER_NEWEST) run.push(interpolateTrend(previous, point, RECORDER_NEWEST));
            break;
        }
        if (point.offset >= 0) run.push(point);
        previous = point;
    }
    if (run.length > 1) runs.push(run);
    return runs;
};

const captureRecorderScene = (scene: RecorderScene): void => {
    fitRecorderScale(scene);
    const base = Math.round(scene.position.value);
    const scratch: RecorderBar = { index: 0, value: null, slot: 0, length: 0, factor: 0 };
    for (let slot = 0; slot < RECORDER_HISTORY; slot += 1) {
        const index = base + slot;
        const inside = index >= 0 && index < scene.values.length;
        scene.ghostLengths[slot] = inside ? resolveRecorderBar(scene, index, scratch).length : 0;
        scene.ghostTrend[slot] = inside ? (resolveTrendSample(scene, index).ratio ?? Number.NaN) : Number.NaN;
    }
};

export { captureRecorderScene, createRecorderScene, fitRecorderScale, readRecorderValue, resolveRecorderBar, resolveRecorderLastStart, resolveRecorderTrendRuns, resolveVisibleRange, useRecorderValues };
