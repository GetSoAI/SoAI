/* SoAI - Wheel scroll hand-off from nested viewports at their edge to the containing viewport [frontend/assets/ts/core/dom/wheelScrollHandoff.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { hasNestedScrollViewport, scrollReachesContainer } from '@core/dom/scrollInputTarget.ts';

interface WheelScrollHandoff {
    handleWheel: (event: WheelEvent) => void;
    dispose: () => void;
}

const HANDOFF_SETTLE_FRAMES = 2;
const WHEEL_LINE_PIXELS = 16;

const resolveWheelPixels = (event: WheelEvent, container: HTMLElement): number => {
    if (event.deltaMode === WheelEvent.DOM_DELTA_LINE) return event.deltaY * WHEEL_LINE_PIXELS;
    if (event.deltaMode === WheelEvent.DOM_DELTA_PAGE) return event.deltaY * container.clientHeight;
    return event.deltaY;
};

const createWheelScrollHandoff = (container: HTMLElement, windowRef: Window): WheelScrollHandoff => {
    let pendingPixels = 0;
    let baselinePosition = 0;
    let remainingFrames = 0;
    let frameId: number | null = null;

    const settle = (): void => {
        remainingFrames -= 1;
        if (remainingFrames > 0) {
            frameId = windowRef.requestAnimationFrame(settle);
            return;
        }
        frameId = null;
        const pixels = pendingPixels;
        pendingPixels = 0;
        if (container.scrollTop === baselinePosition) container.scrollBy({ top: pixels, behavior: 'instant' });
    };

    const handleWheel = (event: WheelEvent): void => {
        if (event.defaultPrevented || event.ctrlKey || event.deltaY === 0) return;
        if (!hasNestedScrollViewport(container, event.target) || !scrollReachesContainer(container, event.target, event.deltaY < 0 ? 'up' : 'down')) return;
        pendingPixels += resolveWheelPixels(event, container);
        if (frameId !== null) return;
        baselinePosition = container.scrollTop;
        remainingFrames = HANDOFF_SETTLE_FRAMES;
        frameId = windowRef.requestAnimationFrame(settle);
    };

    const dispose = (): void => {
        if (frameId !== null) windowRef.cancelAnimationFrame(frameId);
        frameId = null;
        pendingPixels = 0;
    };

    return { handleWheel, dispose };
};

export { createWheelScrollHandoff };
