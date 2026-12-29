/* SoAI - Shared throughput recorder pointer and keyboard inspection [frontend/assets/ts/core/ui/icons/throughputrecorder/grip.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getWindow } from '@core/environment/public.ts';
import { measureViewportBox, measureViewportPoint, type GeometryBox } from '@core/layout/elementGeometry.ts';
import { RECORDER_KEYS, RECORDER_NEWEST } from '@core/ui/icons/throughputrecorder/config.ts';
import { resolveRecorderSlot } from '@core/ui/icons/throughputrecorder/geometry.ts';
import type { RecorderParts } from '@core/ui/icons/throughputrecorder/types.ts';

interface RecorderGripOptions {
    inspect: (slot: number, held: boolean) => void;
    hold: (held: boolean) => void;
    selected: () => number;
    signal: AbortSignal;
}

const KEY_MOVES: Readonly<Record<string, (slot: number) => number>> = {
    ArrowLeft: (slot) => slot - RECORDER_KEYS.step,
    ArrowDown: (slot) => slot - RECORDER_KEYS.step,
    ArrowRight: (slot) => slot + RECORDER_KEYS.step,
    ArrowUp: (slot) => slot + RECORDER_KEYS.step,
    PageDown: (slot) => slot - RECORDER_KEYS.page,
    PageUp: (slot) => slot + RECORDER_KEYS.page,
    Home: () => 0,
    End: () => RECORDER_NEWEST,
    Escape: () => RECORDER_NEWEST
};
const RELEASING_KEYS = new Set(['End', 'Escape']);
const RELEASE_EVENTS = ['pointerup', 'pointercancel', 'lostpointercapture'];

const bindRecorderGrip = ({ root, dial, knob }: RecorderParts, { inspect, hold, selected, signal }: RecorderGripOptions): void => {
    let box: GeometryBox | null = null;
    let grabbed = false;
    const forget = (): void => {
        box = null;
    };
    const aim = (slot: number | null): void => {
        root.classList.toggle('is-aiming', slot !== null);
    };
    const release = (): void => {
        aim(null);
        inspect(RECORDER_NEWEST, false);
    };
    const locate = (event: PointerEvent | MouseEvent): number | null => {
        box ??= measureViewportBox(dial);
        const point = measureViewportPoint(event);
        return resolveRecorderSlot((point.x - box.left) / box.width - 0.5, (point.y - box.top) / box.height - 0.5);
    };
    const follow = (event: PointerEvent): number | null => {
        const slot = locate(event);
        if (slot === null) release();
        else {
            aim(slot);
            inspect(slot, true);
        }
        return slot;
    };
    const isKnobEvent = (event: Event): boolean => event.target instanceof Node && knob.contains(event.target);
    const options = { signal };
    root.addEventListener(
        'pointerdown',
        (event) => {
            grabbed = false;
            if (!event.isPrimary || event.button !== 0 || isKnobEvent(event)) return;
            forget();
            if (follow(event) === null) return;
            grabbed = true;
            root.setPointerCapture(event.pointerId);
            hold(true);
        },
        options
    );
    const letGo = (): void => hold(false);
    for (const type of RELEASE_EVENTS) root.addEventListener(type, letGo, options);
    root.addEventListener(
        'pointermove',
        (event) => {
            if (event.isPrimary && !isKnobEvent(event)) follow(event);
        },
        options
    );
    root.addEventListener('pointerenter', forget, options);
    root.addEventListener('pointerleave', release, options);
    root.addEventListener('pointercancel', release, options);
    root.addEventListener(
        'click',
        (event) => {
            if (grabbed || isKnobEvent(event)) event.stopPropagation();
            grabbed = false;
        },
        options
    );
    dial.addEventListener('blur', release, options);
    dial.addEventListener(
        'keydown',
        (event) => {
            const move = KEY_MOVES[event.key];
            if (!move) return;
            event.preventDefault();
            inspect(Math.max(0, Math.min(RECORDER_NEWEST, move(selected()))), !RELEASING_KEYS.has(event.key));
        },
        options
    );
    const view = getWindow();
    view.addEventListener('scroll', forget, { signal, capture: true, passive: true });
    view.addEventListener('resize', forget, { signal, passive: true });
    view.addEventListener('blur', letGo, options);
};

export { bindRecorderGrip };
