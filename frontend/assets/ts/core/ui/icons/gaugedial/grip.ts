/* SoAI - Shared gauge dial knob grip [frontend/assets/ts/core/ui/icons/gaugedial/grip.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requirePerformanceNow } from '@core/environment/public.ts';
import { measureViewportBox, measureViewportPoint, type GeometryPoint } from '@core/layout/elementGeometry.ts';
import { GAUGE_DIAL_SWEEP_DEG } from '@core/ui/icons/gaugedial/markup.ts';
import { GAUGE_DIAL_KNOB } from '@core/ui/icons/gaugedial/motion.ts';
import { resolveGaugeDial, wakeGaugeDial } from '@core/ui/icons/gaugedial/runtime.ts';

interface GaugeDialGripOptions {
    root: HTMLElement;
    signal: AbortSignal;
}

const CLICK_SUPPRESS_MS = 1000;
const HANDLE_SELECTOR = '.ui-gauge-dial-knurl, .ui-gauge-dial-cap';
const RELEASE_EVENTS = ['pointerup', 'pointercancel', 'lostpointercapture'];

const pointerDegrees = (event: PointerEvent, center: GeometryPoint): number => {
    const point = measureViewportPoint(event);
    return (Math.atan2(point.x - center.x, center.y - point.y) * 180) / Math.PI;
};

const wrapDegrees = (degrees: number): number => ((degrees + 540) % 360) - 180;

const bindGaugeDialGrip = ({ root, signal }: GaugeDialGripOptions): void => {
    const now = requirePerformanceNow();
    let suppressClickUntil = 0;
    root.addEventListener(
        'pointerdown',
        (event) => {
            if (!event.isPrimary || event.button !== 0 || !(event.target instanceof Element)) return;
            const handle = event.target.closest(HANDLE_SELECTOR);
            if (!handle || event.target.closest('.ui-gauge-dial-display')) return;
            const dial = resolveGaugeDial(handle.closest('.ui-gauge-dial'));
            if (!dial) return;
            const box = measureViewportBox(dial.element);
            const center = { x: box.left + box.width / 2, y: box.top + box.height / 2 };
            const knob = dial.knob;
            const from = dial.state.level + knob.offset;
            const pointerId = event.pointerId;
            let lastDegrees = pointerDegrees(event, center);
            let turned = 0;
            let travelled = 0;
            const grip = new AbortController();
            const release = (endEvent?: Event): void => {
                if (grip.signal.aborted || (endEvent instanceof PointerEvent && endEvent.pointerId !== pointerId)) return;
                dial.endGrip = null;
                if (travelled >= GAUGE_DIAL_KNOB.moveDeg) suppressClickUntil = now() + CLICK_SUPPRESS_MS;
                knob.held = false;
                dial.element.classList.remove('is-grabbed', 'is-at-stop');
                grip.abort();
                wakeGaugeDial(dial);
            };
            const turn = (moveEvent: PointerEvent): void => {
                if (moveEvent.pointerId !== pointerId) return;
                const degrees = pointerDegrees(moveEvent, center);
                const delta = wrapDegrees(degrees - lastDegrees);
                turned += delta;
                travelled += Math.abs(delta);
                lastDegrees = degrees;
                const wanted = from + turned / GAUGE_DIAL_SWEEP_DEG;
                knob.target = Math.min(GAUGE_DIAL_KNOB.max, Math.max(GAUGE_DIAL_KNOB.min, wanted));
                const atStop = wanted !== knob.target;
                if (atStop) turned = (knob.target - from) * GAUGE_DIAL_SWEEP_DEG;
                if (atStop !== dial.element.classList.contains('is-at-stop')) dial.element.classList.toggle('is-at-stop', atStop);
                wakeGaugeDial(dial);
            };
            knob.held = true;
            knob.target = from;
            dial.element.classList.add('is-grabbed');
            handle.setPointerCapture(pointerId);
            dial.endGrip = release;
            const listenerOptions = { signal: grip.signal };
            signal.addEventListener('abort', release, listenerOptions);
            const documentRef = handle.ownerDocument;
            documentRef.addEventListener('pointermove', turn, listenerOptions);
            for (const type of RELEASE_EVENTS) documentRef.addEventListener(type, release, listenerOptions);
            event.preventDefault();
        },
        { signal }
    );
    root.addEventListener(
        'click',
        (event) => {
            if (now() > suppressClickUntil) return;
            suppressClickUntil = 0;
            event.stopPropagation();
            event.preventDefault();
        },
        { signal, capture: true }
    );
};

export { bindGaugeDialGrip };
export type { GaugeDialGripOptions };
