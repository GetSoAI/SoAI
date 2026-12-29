/* SoAI - Dashboard titlebar control updates [frontend/assets/ts/pages/dashboard/rendering/titlebar/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, removeWithPresence } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { syncElementShell } from '@core/dom/patching.ts';
import type { TrustedHtml } from '@core/security/public.ts';

const controlButtons = (parent: ParentNode): HTMLButtonElement[] => Array.from(parent.children).filter((child): child is HTMLButtonElement => child instanceof HTMLButtonElement);

export const updateDashboardControls = (container: Element, markup: TrustedHtml): void => {
    const buttons = controlButtons(dom.createFragment(markup));
    const existing = new Map(controlButtons(container).map((button) => [button.id, button]));
    for (const button of buttons) {
        const current = existing.get(button.id);
        if (current) {
            existing.delete(button.id);
            syncElementShell({ target: current, source: button });
        }
        insertWithPresence(container, current ?? button);
    }
    for (const button of existing.values()) removeWithPresence(button);
};
