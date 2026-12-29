/* SoAI - Feedback visibility and content transitions [frontend/assets/ts/core/ui/callout.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CSS_CLASSES } from '@core/cssConstants.ts';
import { animatePresenceMorph, exitWithPresence, isPresenceExiting, measurePresenceSize, prepareEnterWithPresence } from '@core/animations/presence/public.ts';
import { setStatusSurface, type StatusSurfaceOptions } from '@core/ui/statusSurface.ts';

const updateCallout = (surface: HTMLElement, visible: boolean, render: () => void): void => {
    const exiting = isPresenceExiting(surface);
    if (!visible && exiting) return;
    const observesVisibility = surface.hidden || surface.classList.contains(CSS_CLASSES.HIDDEN);
    if (!surface.hasAttribute('data-presence')) surface.setAttribute('data-presence', '');
    if (!surface.hasAttribute('data-presence-atomic')) surface.setAttribute('data-presence-atomic', '');
    const rendered = surface.getClientRects().length > 0 && surface.ownerDocument.visibilityState === 'visible';
    if (!visible && rendered) {
        exitWithPresence(surface, null, render);
        return;
    }
    const previous = visible && rendered && !exiting ? measurePresenceSize(surface) : null;
    render();
    if (!visible) return;
    if (exiting || (!rendered && !observesVisibility)) {
        prepareEnterWithPresence(surface, surface.ownerDocument.visibilityState === 'visible' && surface.getClientRects().length > 0)();
    } else if (previous) {
        const next = measurePresenceSize(surface);
        if (next) animatePresenceMorph(surface, previous, next, { preserveWrapping: true });
    }
};

const setCalloutMessage = (options: StatusSurfaceOptions): void => {
    const { surface, message, tone, hiddenClassName = CSS_CLASSES.HIDDEN } = options;
    const hiddenByClass = surface.classList.contains(hiddenClassName);
    const visibilityMatches = message ? !surface.hidden && !hiddenByClass : options.visibility === 'hiddenAttribute' ? surface.hidden : hiddenByClass;
    if (visibilityMatches && !isPresenceExiting(surface) && surface.textContent === (message ?? '') && surface.dataset['tone'] === tone) return;
    updateCallout(surface, Boolean(message), () => setStatusSurface(options));
};

const setValidationMessage = (surface: HTMLElement, message: string | null): void => {
    if (!isPresenceExiting(surface) && surface.textContent === (message ?? '') && surface.classList.contains('error') === Boolean(message)) return;
    updateCallout(surface, Boolean(message), () => {
        surface.textContent = message ?? '';
        surface.classList.toggle('error', Boolean(message));
    });
};

export { updateCallout, setCalloutMessage, setValidationMessage };
