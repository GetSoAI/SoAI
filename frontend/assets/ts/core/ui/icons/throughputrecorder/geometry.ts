/* SoAI - Shared throughput recorder polar geometry [frontend/assets/ts/core/ui/icons/throughputrecorder/geometry.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { RECORDER_ARC, RECORDER_CENTER, RECORDER_HIT, RECORDER_NEWEST, RECORDER_RING, RECORDER_STEP_DEGREES } from '@core/ui/icons/throughputrecorder/config.ts';
import type { RecorderSpan } from '@core/ui/icons/throughputrecorder/types.ts';

const RADIANS = Math.PI / 180;

const resolveRecorderPointAtRadius = (slot: number, radius: number): RecorderSpan => {
    const angle = (RECORDER_ARC.start + slot * RECORDER_STEP_DEGREES) * RADIANS;
    return [RECORDER_CENTER + Math.sin(angle) * radius, RECORDER_CENTER - Math.cos(angle) * radius];
};

const resolveRecorderPoint = (slot: number, ratio: number, extra = 0): RecorderSpan => resolveRecorderPointAtRadius(slot, RECORDER_RING.inner + RECORDER_RING.span * ratio + extra);

const traceRecorderRadial = (path: CanvasPath, slot: number, from: number, to: number): void => {
    const [startX, startY] = resolveRecorderPointAtRadius(slot, from);
    const [endX, endY] = resolveRecorderPointAtRadius(slot, to);
    path.moveTo(startX, startY);
    path.lineTo(endX, endY);
};

const traceRecorderBar = (path: CanvasPath, slot: number, ratio: number): void => traceRecorderRadial(path, slot, RECORDER_RING.inner, RECORDER_RING.inner + RECORDER_RING.span * ratio);

const resolveRecorderSlot = (horizontal: number, vertical: number): number | null => {
    const distance = Math.hypot(horizontal, vertical);
    const slot = Math.round((Math.atan2(horizontal, -vertical) / RADIANS - RECORDER_ARC.start) / RECORDER_STEP_DEGREES);
    return Number.isFinite(slot) && distance >= RECORDER_HIT.inner && distance <= RECORDER_HIT.outer && slot >= 0 && slot <= RECORDER_NEWEST ? slot : null;
};

export { resolveRecorderPoint, resolveRecorderSlot, traceRecorderBar, traceRecorderRadial };
