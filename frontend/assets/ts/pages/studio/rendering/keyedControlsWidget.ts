/* SoAI - Studio button rows patched by action, with animated membership [frontend/assets/ts/pages/studio/rendering/keyedControlsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, isPresenceExiting, removeWithPresence } from '@core/animations/presence/public.ts';
import { patchOrderedChildren } from '@core/dom/orderedChildPatching.ts';

const patchStudioControls = (host: HTMLElement, incoming: Iterable<Element>, patch: (target: HTMLElement, source: HTMLElement) => boolean): boolean =>
    patchOrderedChildren({
        existingParent: host,
        desiredChildren: Array.from(incoming).filter((node): node is HTMLElement => node instanceof HTMLElement),
        resolveChildKey: (node) => node.dataset['menuCommand'] ?? node.dataset['action'] ?? (node.classList.contains('round-action-menu') ? 'menu' : null),
        insertChild: (parent, node, anchor) => {
            insertWithPresence(parent, node, anchor);
            return node;
        },
        patchChild: (target, source) => {
            const exiting = isPresenceExiting(target);
            if (exiting) insertWithPresence(host, target);
            return patch(target, source) || exiting;
        },
        removeChild: removeWithPresence,
        replaceUnsupportedChildren: () => {
            throw new Error('Studio controls require unique actions');
        }
    });

export { patchStudioControls };
