/* SoAI - Batched text fitting with explicit layout invalidation [frontend/assets/ts/core/layout/textFitting.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getComputedStyleStrict } from '@core/environment/public.ts';
import { applyTextContent } from '@core/dom/textContent.ts';
import { dom } from '@core/dom/dom.ts';
import { collectMutationSubtreeMatches } from '@core/dom/mutationSubtrees.ts';
import { createLayoutFrameManager } from '@core/primitives/layoutFrameManager.ts';

interface TextFitEntry {
    element: HTMLElement;
    fullValue: string;
    compactValue: string;
    className: string;
    compactClasses?: readonly string[];
}

interface TextFitState {
    signature: string;
    parent: Element | null;
    text: string;
    className: string;
    layout: string | null;
}

const fittedText = new WeakMap<HTMLElement, TextFitState>();

const applyFitClass = (element: HTMLElement, className: string): void => {
    if (element.className !== className) element.className = className;
};

const readTextLayout = (element: HTMLElement, fullValue: string): string => {
    const style = getComputedStyleStrict(element);
    const parent = element.parentElement;
    return JSON.stringify([element.clientWidth, element.scrollWidth, parent?.clientWidth, parent?.scrollWidth, style.font, style.fontSize, style.letterSpacing, style.fontFeatureSettings, style.fontVariationSettings, style.textTransform, style.font ? element.ownerDocument.fonts?.check(style.font, fullValue) : null]);
};

const isOverflowing = (element: HTMLElement): boolean => element.scrollWidth > element.clientWidth;

const fitTextToWidth = (entries: readonly TextFitEntry[], options: { layoutChanged?: boolean; context?: string; includeParentOverflow?: boolean } = {}): void => {
    const pending = entries.flatMap((entry) => {
        const signature = JSON.stringify([entry.fullValue, entry.compactValue, entry.className, entry.compactClasses, options.context, options.includeParentOverflow]);
        const previous = fittedText.get(entry.element);
        if ((!options.layoutChanged || previous?.layout === readTextLayout(entry.element, entry.fullValue)) && previous?.signature === signature && previous.parent === entry.element.parentElement && previous.text === entry.element.textContent && previous.className === entry.element.className) return [];
        return [{ ...entry, signature }];
    });
    for (const entry of pending) {
        applyFitClass(entry.element, entry.className);
        applyTextContent(entry.element, entry.fullValue);
    }
    const rendered = pending.filter((entry) => entry.element.clientWidth > 0);
    const compact = rendered.filter((entry) => isOverflowing(entry.element) || (options.includeParentOverflow && entry.element.parentElement !== null && isOverflowing(entry.element.parentElement)));
    for (const entry of compact) applyTextContent(entry.element, entry.compactValue);
    const levels = compact.reduce((maximum, entry) => Math.max(maximum, entry.compactClasses?.length ?? 0), 0);
    let overflowing = compact;
    for (let level = 0; level < levels; level += 1) {
        overflowing = overflowing.filter((entry) => isOverflowing(entry.element));
        for (const entry of overflowing) {
            const className = entry.compactClasses?.[level];
            if (className) applyFitClass(entry.element, `${entry.className} ${className}`);
        }
    }
    for (const entry of rendered) fittedText.set(entry.element, { signature: entry.signature, parent: entry.element.parentElement, text: entry.element.textContent ?? '', className: entry.element.className, layout: options.layoutChanged ? readTextLayout(entry.element, entry.fullValue) : null });
};

const observeTextFitSizes = (root: HTMLElement, selector: string, refit: () => void, signal: AbortSignal): void => {
    if (signal.aborted) return;
    const parents = new Set<HTMLElement>();
    const frame = createLayoutFrameManager();
    const sizes = new ResizeObserver(() => {
        if (!signal.aborted)
            frame.queue(() => {
                if (!signal.aborted) refit();
            });
    });
    const observe = (element: HTMLElement): void => {
        const parent = element.parentElement;
        if (parent && !parents.has(parent)) {
            parents.add(parent);
            sizes.observe(parent);
        }
    };
    dom.resolveAll(selector, root).forEach((element) => {
        if (element instanceof HTMLElement) observe(element);
    });
    const mutations = new MutationObserver((records) => {
        if (signal.aborted) return;
        const matches = collectMutationSubtreeMatches(records, selector, 'added');
        for (const elements of matches.values()) elements.forEach(observe);
        if (records.some((record) => record.removedNodes.length > 0)) {
            for (const parent of parents) {
                if (!root.contains(parent)) {
                    sizes.unobserve(parent);
                    parents.delete(parent);
                }
            }
        }
    });
    mutations.observe(root, { subtree: true, childList: true });
    signal.addEventListener(
        'abort',
        () => {
            mutations.disconnect();
            sizes.disconnect();
            parents.clear();
            frame.cancel();
        },
        { once: true }
    );
};

export { fitTextToWidth, observeTextFitSizes };
export type { TextFitEntry };
