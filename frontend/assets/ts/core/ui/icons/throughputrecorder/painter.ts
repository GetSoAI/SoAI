/* SoAI - Shared throughput recorder canvas painter [frontend/assets/ts/core/ui/icons/throughputrecorder/painter.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getComputedStyleStrict, getDocument } from '@core/environment/public.ts';
import { RECORDER_CENTER, RECORDER_FADE, RECORDER_HISTORY, RECORDER_MARKS, RECORDER_NEWEST, RECORDER_RING, RECORDER_TICKS, RECORDER_VIEW } from '@core/ui/icons/throughputrecorder/config.ts';
import { resolveRecorderPoint, traceRecorderBar, traceRecorderRadial } from '@core/ui/icons/throughputrecorder/geometry.ts';
import { fitRecorderScale, resolveRecorderBar, resolveRecorderTrendRuns, resolveVisibleRange } from '@core/ui/icons/throughputrecorder/scene.ts';
import type { RecorderBar, RecorderPaint, RecorderScene } from '@core/ui/icons/throughputrecorder/types.ts';

interface RecorderPainter {
    readColors(): void;
    resize(width: number, height: number): boolean;
    draw(scene: RecorderScene, paint: RecorderPaint): void;
}

type RecorderColor = 'glass' | 'track' | 'tick' | 'ink' | 'start' | 'middle' | 'end' | 'halo';

const COLOR_TOKENS: Readonly<Record<RecorderColor, string>> = {
    glass: '--ui-throughput-recorder-glass',
    track: '--ui-throughput-recorder-track',
    tick: '--ui-throughput-recorder-tick',
    ink: '--ui-throughput-recorder-ink',
    start: '--ui-throughput-recorder-start',
    middle: '--ui-throughput-recorder-middle',
    end: '--ui-throughput-recorder-end',
    halo: '--ui-throughput-recorder-halo'
};
const COLOR_NAMES: readonly RecorderColor[] = ['glass', 'track', 'tick', 'ink', 'start', 'middle', 'end', 'halo'];
const FULL_TURN = Math.PI * 2;
const SETTLED = 1;

const createRecorderPainter = (canvas: HTMLCanvasElement, tokenSource: HTMLElement): RecorderPainter => {
    const context = canvas.getContext('2d');
    const tracks = getDocument().createElement('canvas');
    const trackContext = tracks.getContext('2d');
    const pool: RecorderBar[] = Array.from({ length: RECORDER_HISTORY + 1 }, () => ({ index: 0, value: null, slot: 0, length: 0, factor: 0 }));
    const bars: RecorderBar[] = [];
    const colors = new Map<RecorderColor, string>();
    let gradient: CanvasGradient | null = null;

    const color = (name: RecorderColor): string => colors.get(name) ?? '';

    const drawTracks = (): void => {
        tracks.width = canvas.width;
        tracks.height = canvas.height;
        if (!trackContext || !canvas.width || !colors.size) return;
        const unit = canvas.width / RECORDER_VIEW;
        trackContext.setTransform(unit, 0, 0, unit, 0, 0);
        trackContext.lineCap = 'round';
        trackContext.lineWidth = RECORDER_RING.barWidth;
        trackContext.strokeStyle = color('track');
        trackContext.beginPath();
        for (let slot = 0; slot < RECORDER_HISTORY; slot += 1) traceRecorderRadial(trackContext, slot, RECORDER_RING.inner, RECORDER_RING.inner + RECORDER_RING.span);
        trackContext.stroke();
        trackContext.strokeStyle = color('tick');
        for (const major of [false, true]) {
            const [from, to] = major ? RECORDER_TICKS.major : RECORDER_TICKS.minor;
            trackContext.lineWidth = major ? RECORDER_TICKS.majorWidth : RECORDER_TICKS.minorWidth;
            trackContext.beginPath();
            for (let slot = RECORDER_NEWEST; slot >= 0; slot -= RECORDER_TICKS.every) {
                if (((RECORDER_NEWEST - slot) % RECORDER_TICKS.majorEvery === 0) === major) traceRecorderRadial(trackContext, slot, from, to);
            }
            trackContext.stroke();
        }
    };

    const readColors = (): void => {
        if (!context || !tokenSource.isConnected) return;
        const style = getComputedStyleStrict(tokenSource);
        const next = COLOR_NAMES.map((name): [RecorderColor, string] => [name, style.getPropertyValue(COLOR_TOKENS[name]).trim()]);
        if (next.some(([, value]) => !value) || next.every(([name, value]) => colors.get(name) === value)) return;
        for (const [name, value] of next) colors.set(name, value);
        gradient = context.createRadialGradient(RECORDER_CENTER, RECORDER_CENTER, RECORDER_RING.inner, RECORDER_CENTER, RECORDER_CENTER, RECORDER_RING.inner + RECORDER_RING.span);
        gradient.addColorStop(0, color('start'));
        gradient.addColorStop(0.5, color('middle'));
        gradient.addColorStop(0.82, color('end'));
        gradient.addColorStop(1, color('end'));
        drawTracks();
    };

    const resize = (width: number, height: number): boolean => {
        if (width === canvas.width && height === canvas.height) return false;
        canvas.width = width;
        canvas.height = height;
        drawTracks();
        return true;
    };

    const fillDot = (paint: CanvasRenderingContext2D, centerX: number, centerY: number, radius: number, style: string): void => {
        paint.fillStyle = style;
        paint.beginPath();
        paint.arc(centerX, centerY, radius, 0, FULL_TURN);
        paint.fill();
    };

    const drawHollow = (paint: CanvasRenderingContext2D): void => {
        paint.strokeStyle = color('glass');
        paint.lineWidth = RECORDER_MARKS.hollowWidth;
        for (const bar of bars) {
            if (bar.value !== null || bar.length > 0) continue;
            paint.globalAlpha = bar.factor;
            paint.beginPath();
            traceRecorderRadial(paint, bar.slot, RECORDER_RING.inner, RECORDER_RING.inner + RECORDER_RING.span);
            paint.stroke();
        }
    };

    const drawTrend = (paint: CanvasRenderingContext2D, scene: RecorderScene, dim: number): void => {
        const runs = resolveRecorderTrendRuns(scene);
        const end = runs.at(-1)?.at(-1);
        if (!end) return;
        const strength = 1 - RECORDER_FADE.inspectTrend * dim;
        paint.lineJoin = 'round';
        paint.beginPath();
        for (const run of runs) {
            const points = run.map((point) => resolveRecorderPoint(point.offset, point.ratio));
            points.forEach(([pointX, pointY], index) => {
                const next = points[index + 1];
                if (index === 0) paint.moveTo(pointX, pointY);
                else if (!next) paint.lineTo(pointX, pointY);
                else paint.quadraticCurveTo(pointX, pointY, (pointX + next[0]) / 2, (pointY + next[1]) / 2);
            });
        }
        paint.globalAlpha = RECORDER_FADE.trendCasing * strength;
        paint.strokeStyle = color('glass');
        paint.lineWidth = RECORDER_MARKS.trendCasing;
        paint.stroke();
        paint.globalAlpha = RECORDER_FADE.trendLine * strength;
        paint.strokeStyle = color('ink');
        paint.lineWidth = RECORDER_MARKS.trendLine;
        paint.stroke();
        if (end.offset < RECORDER_NEWEST - 0.001) return;
        const [markerX, markerY] = resolveRecorderPoint(end.offset, end.ratio);
        paint.globalAlpha = RECORDER_FADE.trendMarkerCasing * strength;
        fillDot(paint, markerX, markerY, RECORDER_MARKS.trendMarkerCasing, color('glass'));
        paint.globalAlpha = RECORDER_FADE.trendMarker * strength;
        paint.lineWidth = RECORDER_MARKS.trendMarkerStroke;
        paint.beginPath();
        paint.arc(markerX, markerY, RECORDER_MARKS.trendMarker, 0, FULL_TURN);
        paint.stroke();
    };

    const drawBars = (paint: CanvasRenderingContext2D, focus: number, fade: number): void => {
        paint.globalAlpha = fade;
        paint.strokeStyle = gradient ?? color('end');
        paint.lineWidth = RECORDER_RING.barWidth;
        paint.beginPath();
        for (const bar of bars) {
            if (bar.index !== focus && bar.factor >= SETTLED && bar.value && bar.length > 0) traceRecorderBar(paint, bar.slot, bar.length);
        }
        paint.stroke();
        for (const bar of bars) {
            if (bar.index === focus || bar.factor <= 0 || bar.length <= 0 || (bar.factor >= SETTLED && bar.value)) continue;
            const growth = bar.value ? 1 : Math.min(1, (bar.length * RECORDER_RING.span) / RECORDER_MARKS.zeroGrowth);
            paint.globalAlpha = fade * bar.factor * growth;
            paint.beginPath();
            traceRecorderBar(paint, bar.slot, bar.length);
            paint.stroke();
        }
    };

    const drawPeak = (paint: CanvasRenderingContext2D, bar: RecorderBar | null, dim: number, ghost: number): void => {
        if (!bar || bar.factor <= 0 || bar.length <= 0) return;
        const [peakX, peakY] = resolveRecorderPoint(bar.slot, bar.length, RECORDER_MARKS.peakGap);
        paint.globalAlpha = bar.factor * (1 - RECORDER_FADE.inspectPeak * dim) * (1 - ghost);
        fillDot(paint, peakX, peakY, RECORDER_MARKS.peakRadius, color('end'));
    };

    const drawHead = (paint: CanvasRenderingContext2D, head: RecorderBar | null, unit: number): void => {
        if (!head || head.factor <= 0) return;
        paint.globalAlpha = head.factor;
        if (head.length > 0) {
            paint.strokeStyle = color('ink');
            paint.shadowColor = color('halo');
            paint.shadowBlur = RECORDER_MARKS.headGlow * unit;
            paint.beginPath();
            traceRecorderBar(paint, head.slot, head.length);
            paint.stroke();
            paint.shadowBlur = 0;
        }
        if (head.value === null) return;
        const [headX, headY] = resolveRecorderPoint(head.slot, Math.max(0, head.length));
        fillDot(paint, headX, headY, RECORDER_MARKS.headHalo, color('halo'));
        fillDot(paint, headX, headY, RECORDER_MARKS.headRadius, color('ink'));
    };

    const draw = (scene: RecorderScene, { focus, peak, dim }: RecorderPaint): void => {
        if (!context || !canvas.width || !colors.size) return;
        const unit = canvas.width / RECORDER_VIEW;
        fitRecorderScale(scene);
        context.setTransform(1, 0, 0, 1, 0, 0);
        context.clearRect(0, 0, canvas.width, canvas.height);
        context.drawImage(tracks, 0, 0);
        context.setTransform(unit, 0, 0, unit, 0, 0);
        context.lineCap = 'round';
        const [first, last] = resolveVisibleRange(scene);
        bars.length = 0;
        let head: RecorderBar | null = null;
        let peakBar: RecorderBar | null = null;
        for (let index = first; index <= last; index += 1) {
            const bar = resolveRecorderBar(scene, index, pool[bars.length] ?? { index: 0, value: null, slot: 0, length: 0, factor: 0 });
            bars.push(bar);
            if (index === focus) head = bar;
            if (index === peak) peakBar = bar;
        }
        drawHollow(context);
        drawTrend(context, scene, dim);
        drawBars(context, focus, 1 - RECORDER_FADE.inspectBars * dim);
        if (peak !== focus) drawPeak(context, peakBar, dim, scene.ghost.value);
        drawHead(context, head, unit);
        context.globalAlpha = 1;
    };

    return { readColors, resize, draw };
};

export { createRecorderPainter };
