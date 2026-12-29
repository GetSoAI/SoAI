/* SoAI - Shared gauge dial frame loop [frontend/assets/ts/core/ui/icons/gaugedial/runtime.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { getDocument, getRequestAnimationFrame, requirePerformanceNow } from '@core/environment/public.ts';
import { resolveFrameSeconds, stepGaugeDial } from '@core/ui/icons/gaugedial/motion.ts';
import { refitGaugeDialReadout } from '@core/ui/icons/gaugedial/painter.ts';
import type { GaugeDial } from '@core/ui/icons/gaugedial/types.ts';

const dialsByElement = new WeakMap<Element, GaugeDial>();
const activeDials = new Set<GaugeDial>();
let frameHandle = 0;
let lastFrameTimestamp = 0;
let resizeObserver: ResizeObserver | null = null;

const refitResizedDials = (entries: ResizeObserverEntry[]): void => {
    for (const { target, contentRect } of entries) {
        const dial = dialsByElement.get(target);
        if (!dial) continue;
        if (!target.isConnected) {
            dial.endGrip?.();
            if (dial.fittedSize) {
                resizeObserver?.unobserve(target);
                dial.observed = false;
                continue;
            }
        }
        if (!contentRect.width || contentRect.width === dial.fittedSize) continue;
        const refit = dial.fittedSize !== 0;
        dial.fittedSize = contentRect.width;
        if (refit) refitGaugeDialReadout(dial);
    }
};

const observeGaugeDialSize = (dial: GaugeDial): void => {
    resizeObserver ??= new ResizeObserver(refitResizedDials);
    resizeObserver.observe(dial.element);
    dial.observed = true;
};

const registerGaugeDial = (dial: GaugeDial): void => {
    dialsByElement.set(dial.element, dial);
    observeGaugeDialSize(dial);
};

const resolveGaugeDial = (element: Element | null): GaugeDial | null => (element ? (dialsByElement.get(element) ?? null) : null);

const tickGaugeDials = (timestamp: number): void => {
    const seconds = resolveFrameSeconds(timestamp, lastFrameTimestamp);
    const reduced = isReducedAnimationScope(getDocument());
    lastFrameTimestamp = timestamp;
    for (const dial of activeDials) {
        if (!stepGaugeDial(dial, seconds, timestamp, reduced || !dial.element.isConnected)) activeDials.delete(dial);
    }
    frameHandle = activeDials.size ? getRequestAnimationFrame()(tickGaugeDials) : 0;
};

const settleGaugeDial = (dial: GaugeDial): void => {
    activeDials.delete(dial);
    stepGaugeDial(dial, 0, requirePerformanceNow()(), true);
};

const wakeGaugeDial = (dial: GaugeDial): void => {
    activeDials.add(dial);
    if (frameHandle) return;
    lastFrameTimestamp = requirePerformanceNow()();
    frameHandle = getRequestAnimationFrame()(tickGaugeDials);
};

export { observeGaugeDialSize, registerGaugeDial, resolveGaugeDial, settleGaugeDial, wakeGaugeDial };
