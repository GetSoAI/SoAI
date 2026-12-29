/* SoAI - Chat feature stream DOM queries [frontend/assets/ts/features/chat/stream/streamDomQueries.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';

const collectMatchingElements = (root: Element, selector: string): HTMLElement[] => {
    const results: HTMLElement[] = [];
    if (root instanceof HTMLElement && root.matches(selector)) {
        results.push(root);
    }
    for (const candidate of dom.resolveAll(selector, root)) {
        if (candidate instanceof HTMLElement) {
            results.push(candidate);
        }
    }
    return results;
};

export { collectMatchingElements };
