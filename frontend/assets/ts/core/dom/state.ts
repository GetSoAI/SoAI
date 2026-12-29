/* SoAI - Shared DOM scroll state [frontend/assets/ts/core/dom/state.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getRequestAnimationFrame } from '@core/environment/public.ts';
import { isElementNode, isHTMLElement } from '@core/typeGuards.ts';
import type { ScrollStateEntry } from '@core/dom/types.ts';

type ScrollRestoreAxis = 'top' | 'left';
type PendingScrollRestore = Record<ScrollRestoreAxis, number | null>;

const scrolledElements = new WeakSet<Element>();
const pendingScrollRestores = new WeakMap<Element, PendingScrollRestore>();
let scrollTrackedDocument: Document | null = null;

const recordScrolledElement = (event: Event): void => {
    if (isElementNode(event.target)) {
        scrolledElements.add(event.target);
    }
};

const trackScrolledElements = (documentRef: Document): void => {
    if (scrollTrackedDocument === documentRef) return;
    scrollTrackedDocument?.removeEventListener('scroll', recordScrolledElement, true);
    documentRef.addEventListener('scroll', recordScrolledElement, { capture: true, passive: true });
    scrollTrackedDocument = documentRef;
};

const captureScrollState = (element: HTMLElement): ScrollStateEntry[] => {
    if (!isHTMLElement(element)) return [];
    if (element.ownerDocument === scrollTrackedDocument && !scrolledElements.has(element)) return [];
    if (element.scrollTop === 0 && element.scrollLeft === 0) return [];

    const canScroll = (element.scrollHeight > element.clientHeight && element.clientHeight > 0) || (element.scrollWidth > element.clientWidth && element.clientWidth > 0);

    if (!canScroll) return [];

    return [
        {
            element,
            top: element.scrollTop,
            left: element.scrollLeft
        }
    ];
};

const cancelScrollRestore = (element: Element, axis: ScrollRestoreAxis): void => {
    const pending = pendingScrollRestores.get(element);
    if (pending) {
        pending[axis] = null;
    }
};

const restoreScrollState = (entries: ScrollStateEntry[]): void => {
    if (!entries.length) {
        return;
    }

    const targets = entries.map((entry) => {
        const target: PendingScrollRestore = { top: entry.top, left: entry.left };
        pendingScrollRestores.set(entry.element, target);
        return { element: entry.element, target };
    });

    const applyState = (): void => {
        for (const { element, target } of targets) {
            if (pendingScrollRestores.get(element) !== target) continue;
            pendingScrollRestores.delete(element);
            if (!isHTMLElement(element)) continue;
            if (target.top !== null && element.scrollTop !== target.top) {
                element.scrollTop = target.top;
            }
            if (target.left !== null && element.scrollLeft !== target.left) {
                element.scrollLeft = target.left;
            }
        }
    };

    const requestAnimationFrame = getRequestAnimationFrame();
    requestAnimationFrame(() => {
        requestAnimationFrame(applyState);
    });
};

export { cancelScrollRestore, captureScrollState, restoreScrollState, trackScrolledElements };
export type { ScrollRestoreAxis };
