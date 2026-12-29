/* SoAI - Log membership transactions with append trimming and viewport continuity [frontend/assets/ts/features/logging/logRowReconciliation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { patchOrderedChildren } from '@core/dom/orderedChildPatching.ts';
import { captureViewportAnchor, restoreViewportAnchor } from '@core/data/boundedcollectionrenderer/transaction.ts';
import { dom } from '@core/dom/dom.ts';

interface LogRowTransaction {
    output: HTMLElement;
    desired: readonly HTMLElement[];
    previousKeys: readonly string[];
    following: boolean;
    remove(node: Node): void;
    replace(output: Element, fragment: DocumentFragment): void;
}

const commitLogRows = ({ output, desired, previousKeys, following, remove, replace }: LogRowTransaction): void => {
    const anchor = following ? null : captureViewportAnchor(output, new Set(desired), true);
    const first = desired[0]?.dataset['collectionId'];
    const start = first === undefined ? -1 : previousKeys.indexOf(first);
    const surviving = start < 0 ? [] : previousKeys.slice(start);
    const appending = start >= 0 && surviving.every((key, index) => desired[index]?.dataset['collectionId'] === key) && desired.slice(surviving.length).every((node) => node.parentNode !== output);
    if (appending) {
        for (let index = 0; index < start; index += 1) {
            const child = output.firstChild;
            if (child) remove(child);
        }
        const arriving = desired.slice(surviving.length);
        if (arriving.length > 0) {
            const fragment = dom.createFragment();
            fragment.append(...arriving);
            output.append(fragment);
        }
    } else {
        patchOrderedChildren({
            existingParent: output,
            desiredChildren: desired,
            resolveChildKey: (child) => child.dataset['collectionId'] ?? null,
            insertChild: (parent, child, anchorNode) => {
                parent.insertBefore(child, anchorNode);
                return child;
            },
            patchChild: () => false,
            removeChild: remove,
            replaceUnsupportedChildren: () => {
                const fragment = dom.createFragment();
                fragment.append(...desired);
                replace(output, fragment);
                return true;
            }
        });
    }
    if (anchor) restoreViewportAnchor(output, anchor);
};

export { commitLogRows };
