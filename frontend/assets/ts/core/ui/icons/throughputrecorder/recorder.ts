/* SoAI - Shared throughput recorder [frontend/assets/ts/core/ui/icons/throughputrecorder/recorder.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { syncAttributeValue, syncStyleProperty } from '@core/dom/patching.ts';
import { applyTextContent } from '@core/dom/textContent.ts';
import { getCancelAnimationFrame, getRequestAnimationFrame, requirePerformanceNow } from '@core/environment/public.ts';
import { RECORDER_EASING, RECORDER_NEWEST, RECORDER_SWEEP, RECORDER_TIMING } from '@core/ui/icons/throughputrecorder/config.ts';
import { bindRecorderGrip } from '@core/ui/icons/throughputrecorder/grip.ts';
import { createRecorderParts } from '@core/ui/icons/throughputrecorder/markup.ts';
import { advanceRecorderMotion, createRecorderMotion, jumpRecorderMotion, retargetRecorderMotion } from '@core/ui/icons/throughputrecorder/motion.ts';
import { createRecorderPainter } from '@core/ui/icons/throughputrecorder/painter.ts';
import { observeRecorderRuntime } from '@core/ui/icons/throughputrecorder/runtime.ts';
import { captureRecorderScene, createRecorderScene, readRecorderValue, resolveRecorderLastStart, useRecorderValues } from '@core/ui/icons/throughputrecorder/scene.ts';
import { clearThroughputRecorderHistory, findRecorderPeak, formatRecorderLevel, formatRecorderRate, resolveRecorderDigitsFit, resolveRecorderScale } from '@core/ui/icons/throughputrecorder/series.ts';
import type { RecorderMode, RecorderMotion, ThroughputRecorder, ThroughputRecorderMetric, ThroughputRecorderOptions } from '@core/ui/icons/throughputrecorder/types.ts';

interface RecorderUpdate {
    apply?: () => void;
    mode?: RecorderMode;
    count?: boolean;
}

interface RecorderView {
    selected: number;
    inspecting: boolean;
    peak: number;
    frame: number;
    readingEmpty: boolean;
    frozen: boolean;
    level: number | null;
    activeLevels: number;
    dropped: number;
}

const KNOB_FRAMES: Keyframe[] = [{ transform: 'rotate(0deg) scale(1)' }, { transform: 'rotate(50deg) scale(0.82)', offset: 0.16 }, { transform: 'rotate(310deg) scale(1.06)', offset: 0.62 }, { transform: 'rotate(360deg) scale(1)' }];
const GLOW_FRAMES: Keyframe[] = [{ opacity: 0 }, { opacity: 1, offset: 0.2 }, { opacity: 0 }];

const createThroughputRecorder = ({ history, metrics, metric: initialMetric, copy }: ThroughputRecorderOptions): ThroughputRecorder => {
    const resolveMetric = (key: string): ThroughputRecorderMetric => {
        const found = metrics.find((candidate) => candidate.key === key);
        if (!found) throw new Error(`Throughput recorder has no metric ${key}`);
        return found;
    };
    const lifetime = new AbortController();
    const signal = lifetime.signal;
    const parts = createRecorderParts(metrics, copy);
    const { root } = parts;
    const now = requirePerformanceNow();
    const requestFrame = getRequestAnimationFrame();
    const cancelFrame = getCancelAnimationFrame();
    const painter = createRecorderPainter(parts.canvas, root);
    let metric = resolveMetric(initialMetric);
    const scene = createRecorderScene(history, metric.floor);
    const dim = createRecorderMotion(0);
    const reading = createRecorderMotion(0);
    const motions: readonly RecorderMotion[] = [scene.position, scene.scale, scene.ghost, dim, reading];
    const view: RecorderView = { selected: RECORDER_NEWEST, inspecting: false, peak: -1, frame: 0, readingEmpty: false, frozen: false, level: null, activeLevels: 0, dropped: history.dropped };

    const duration = (base: number): number => (runtime.animating() ? scaleAnimationDurationMs(base, root) : 0);
    const tween = (motion: RecorderMotion, to: number, base: number, time: number): void => retargetRecorderMotion(motion, to, duration(base), time);

    const paintNow = (): void => {
        if (!runtime.presented()) return;
        painter.draw(scene, { focus: scene.position.to + view.selected, peak: view.peak, dim: dim.value });
        const text = view.readingEmpty ? copy.getMissingLabel() : formatRecorderRate(reading.value, metric.decimals);
        applyTextContent(parts.value, text);
        syncStyleProperty(parts.value, '--ui-throughput-recorder-fit', resolveRecorderDigitsFit(text).toFixed(3));
    };
    const settle = (): void => {
        if (view.frame) cancelFrame(view.frame);
        view.frame = 0;
        for (const motion of motions) jumpRecorderMotion(motion, motion.to);
    };
    const render = (time: number): void => {
        view.frame = 0;
        let moving = false;
        for (const motion of motions) moving = advanceRecorderMotion(motion, time) || moving;
        paintNow();
        if (moving) request();
    };
    function request(): void {
        if (view.frame) return;
        if (runtime.animating()) {
            view.frame = requestFrame(render);
            return;
        }
        settle();
        paintNow();
    }

    const runtime = observeRecorderRuntime(parts, {
        onSize: (width, height) => {
            if (painter.resize(width, height)) paintNow();
        },
        onChange: () => {
            painter.readColors();
            if (!runtime.animating()) settle();
            paintNow();
        },
        signal
    });

    const readout = (time: number, base: number): void => {
        const index = scene.position.to + view.selected;
        const value = readRecorderValue(scene, index);
        if (value === null || view.readingEmpty || !base) jumpRecorderMotion(reading, value ?? 0);
        else tween(reading, value, base, time);
        view.readingEmpty = value === null;
        root.classList.toggle('is-idle', value === 0);
        root.classList.toggle('is-unavailable', view.readingEmpty);
        const age = view.selected === RECORDER_NEWEST ? copy.getNowLabel() : copy.formatAge(RECORDER_NEWEST - view.selected);
        applyTextContent(parts.age, age);
        syncAttributeValue(parts.dial, 'aria-valuenow', String(view.selected - RECORDER_NEWEST));
        syncAttributeValue(parts.dial, 'aria-valuetext', `${age}, ${value === null ? copy.getNoDataLabel() : `${formatRecorderRate(value, metric.decimals)} ${metric.getUnit()}`}`);
    };

    const showLevels = (scale: number, delay: number): void => {
        if (scale === view.level) return;
        view.level = scale;
        view.activeLevels = 1 - view.activeLevels;
        parts.levels.forEach((group, index) => {
            const shown = index === view.activeLevels;
            if (shown) {
                const [middle, top] = Array.from(group.children);
                if (middle) applyTextContent(middle, formatRecorderLevel(scale / 2));
                if (top) applyTextContent(top, formatRecorderLevel(scale));
            }
            syncStyleProperty(group, '--ui-throughput-recorder-level-delay', `${delay}ms`);
            group.classList.toggle('is-shown', shown);
        });
    };

    const showMetric = (): void => {
        metrics.forEach((candidate, index) => parts.units[index]?.classList.toggle('is-shown', candidate === metric));
        useRecorderValues(scene, history.series.get(metric.key) ?? []);
    };

    const followTrim = (): void => {
        const shift = history.dropped - view.dropped;
        if (!shift) return;
        view.dropped = history.dropped;
        useRecorderValues(scene, scene.values);
        scene.position.from -= shift;
        scene.position.to -= shift;
        scene.position.value -= shift;
        if (view.peak >= 0) view.peak -= shift;
    };

    const update = ({ apply, mode = 'auto', count = true }: RecorderUpdate = {}): void => {
        followTrim();
        const time = now();
        for (const motion of motions) advanceRecorderMotion(motion, time);
        const live = runtime.animating();
        const structural = apply !== undefined || mode !== 'auto';
        if (live && structural) captureRecorderScene(scene);
        apply?.();
        useRecorderValues(scene, scene.values);
        const next = resolveRecorderLastStart(scene);
        const delta = next - scene.position.to;
        const settled = scene.ghost.value < RECORDER_SWEEP.settledGhost || scene.sweeping;
        const scroll = live && !structural && delta !== 0 && Math.abs(delta) <= RECORDER_SWEEP.scrollLimit && settled;
        const blend = live && !scroll && (structural || delta !== 0);
        if (blend && !structural) captureRecorderScene(scene);
        const peak = findRecorderPeak(scene.values, next, history.clearedBefore);
        const scale = resolveRecorderScale(peak.peak, metric.floor);
        if (scroll) {
            if (!scene.sweeping) jumpRecorderMotion(scene.ghost, 0);
            tween(scene.position, next, RECORDER_TIMING.move, time);
            tween(scene.scale, scale, scale >= scene.scale.value ? RECORDER_TIMING.move : RECORDER_TIMING.shrink, time);
        } else {
            scene.sweeping = blend && mode === 'sweep';
            jumpRecorderMotion(scene.position, next);
            jumpRecorderMotion(scene.scale, scale);
            jumpRecorderMotion(scene.ghost, blend ? 1 : 0);
            if (blend) tween(scene.ghost, 0, scene.sweeping ? RECORDER_TIMING.sweep : RECORDER_TIMING.morph, time);
        }
        view.peak = peak.index;
        const sweep = scene.sweeping && !scroll;
        showLevels(scale, sweep ? Math.round(duration(RECORDER_TIMING.sweep) * RECORDER_SWEEP.labelDelay) : 0);
        readout(time, !count ? 0 : sweep ? RECORDER_TIMING.sweep : scroll ? RECORDER_TIMING.move : blend ? RECORDER_TIMING.morph : 0);
        request();
    };

    const inspect = (slot: number, held: boolean): void => {
        if (view.inspecting === held && view.selected === slot) return;
        const time = now();
        if (view.inspecting !== held) {
            view.inspecting = held;
            tween(dim, held ? 1 : 0, RECORDER_TIMING.highlight, time);
        }
        view.selected = slot;
        readout(time, 0);
        request();
    };

    const hold = (held: boolean): void => {
        if (view.frozen === held) return;
        view.frozen = held;
        root.classList.toggle('is-held', held);
        if (!held) update();
    };

    const playKnob = (): void => {
        const knobDuration = duration(RECORDER_TIMING.knob);
        if (!knobDuration) return;
        parts.cap.animate(KNOB_FRAMES, { duration: knobDuration, easing: RECORDER_EASING.knob });
        parts.glow.animate(GLOW_FRAMES, { duration: duration(RECORDER_TIMING.knobGlow), easing: RECORDER_EASING.glow });
    };

    const recorder: ThroughputRecorder = {
        element: root,
        advance: () => {
            if (view.frozen) followTrim();
            else update();
        },
        setMetric: (key) => {
            const next = resolveMetric(key);
            if (next === metric) return;
            update({
                mode: 'morph',
                count: false,
                apply: () => {
                    metric = next;
                    showMetric();
                }
            });
        },
        reset: () => {
            if (view.inspecting) inspect(RECORDER_NEWEST, false);
            update({ mode: 'sweep', apply: () => clearThroughputRecorderHistory(history) });
            playKnob();
        },
        destroy: () => {
            settle();
            lifetime.abort();
        }
    };

    bindRecorderGrip(parts, { inspect, hold, selected: () => view.selected, signal });
    parts.knob.addEventListener('click', recorder.reset, { signal });
    showMetric();
    update();
    settle();
    return recorder;
};

export { createThroughputRecorder };
