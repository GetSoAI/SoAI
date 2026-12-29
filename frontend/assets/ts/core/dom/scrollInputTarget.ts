/* SoAI - Scroll input routing through nested DOM viewports [frontend/assets/ts/core/dom/scrollInputTarget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureScrollEdges } from '@core/dom/scrollGeometry.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';

interface NestedScrollViewport {
    element: Element;
    overscrollBehavior: string;
}

const collectNestedScrollViewports = (container: HTMLElement, target: Node): NestedScrollViewport[] => {
    const viewports: NestedScrollViewport[] = [];
    for (let element = target instanceof Element ? target : target.parentElement; element !== null && element !== container; element = element.parentElement) {
        if (element.scrollHeight <= element.clientHeight) continue;
        const style = getComputedStyleStrict(element);
        if (['auto', 'scroll', 'overlay'].includes(style.overflowY)) viewports.push({ element, overscrollBehavior: style.overscrollBehaviorY });
    }
    return viewports;
};

const scrollReachesContainer = (container: HTMLElement, target: EventTarget | null, direction: 'up' | 'down' | null): boolean => {
    if (!(target instanceof Node)) return false;
    if (target === container.ownerDocument.body) return true;
    for (const { element, overscrollBehavior } of collectNestedScrollViewports(container, target)) {
        const edges = measureScrollEdges({ position: element.scrollTop, extent: element.scrollHeight, viewport: element.clientHeight, tolerance: 1 });
        if (direction === null || (direction === 'up' && !edges.atStart) || (direction === 'down' && !edges.atEnd) || overscrollBehavior === 'contain' || overscrollBehavior === 'none') return false;
    }
    return container.contains(target);
};

const hasNestedScrollViewport = (container: HTMLElement, target: EventTarget | null): boolean => target instanceof Node && container.contains(target) && collectNestedScrollViewports(container, target).length > 0;

export { hasNestedScrollViewport, scrollReachesContainer };
