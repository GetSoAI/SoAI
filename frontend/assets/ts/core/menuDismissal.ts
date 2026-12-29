/* SoAI - Shared menu dismissal boundaries [frontend/assets/ts/core/menuDismissal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';

type MenuDismissalReason = 'outside' | 'modal';

const bindMenuDismissal = (options: { documentRef: Document; elements(): readonly (Element | null)[]; isOpen(): boolean; dismiss(reason: MenuDismissalReason): void; signal?: AbortSignal }): (() => void) => {
    const dismissOutside = (event: Event): void => {
        const target = event.target;
        if (!options.isOpen() || !(target instanceof Node)) return;
        if (options.elements().some((element) => element?.contains(target))) return;
        options.dismiss('outside');
    };
    const dismissForModal = (): void => {
        if (options.isOpen()) options.dismiss('modal');
    };
    return bindEventGroup(
        [
            { target: options.documentRef, type: 'pointerdown', listener: dismissOutside, options: { capture: true } },
            { target: options.documentRef, type: 'click', listener: dismissOutside, options: { capture: true } },
            { target: options.documentRef, type: 'focusin', listener: dismissOutside, options: { capture: true } },
            { target: options.documentRef, type: 'core.modal.open', listener: dismissForModal, options: { capture: true } }
        ],
        options.signal
    );
};

export { bindMenuDismissal };
