/* SoAI - Single-pass matching of overlapping DOM mutation subtrees [frontend/assets/ts/core/dom/mutationSubtrees.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';

const collectMutationSubtreeMatches = (records: readonly MutationRecord[], selector: string, type: 'added' | 'removed'): Map<HTMLElement, HTMLElement[]> => {
    const matchesByRoot = new Map<HTMLElement, HTMLElement[]>();
    for (const record of records) {
        if (record.type !== 'childList') continue;
        const nodes = type === 'added' ? record.addedNodes : record.removedNodes;
        for (const node of nodes) if (node instanceof HTMLElement && !matchesByRoot.has(node)) matchesByRoot.set(node, []);
    }
    for (const root of matchesByRoot.keys()) {
        let parent = root.parentElement;
        while (parent && !matchesByRoot.has(parent)) parent = parent.parentElement;
        if (parent) continue;
        const descendants = root.firstElementChild === null ? [] : dom.resolveAll(selector, root);
        const matches = root.matches(selector) ? [root, ...descendants] : descendants;
        for (const match of matches) {
            if (!(match instanceof HTMLElement)) continue;
            let ancestor: HTMLElement | null = match;
            while (ancestor) {
                matchesByRoot.get(ancestor)?.push(match);
                if (ancestor === root) break;
                ancestor = ancestor.parentElement;
            }
        }
    }
    return matchesByRoot;
};

export { collectMutationSubtreeMatches };
