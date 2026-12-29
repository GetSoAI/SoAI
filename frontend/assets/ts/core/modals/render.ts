/* SoAI - Shared modals render [frontend/assets/ts/core/modals/render.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { animatePresenceExit, exitWithPresence, isPresenceAnimating, isPresenceExiting, prepareEnterWithPresence, preparePresenceEnter, resolvePresenceAnimation, stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { resolveModalLayoutContract } from '@core/modals/layoutPresets.ts';
import type { ModalConfig, ModalLayoutPreset } from '@core/modals/types.ts';

const getModalOverlay = (modal: Element): Element | null => dom.resolve('.modal-overlay', modal);
const getModalContent = (modal: Element): Element | null => dom.resolve('.modal-content', modal);

const resolveOtherModals = (modal: Element): Element[] => dom.resolveAll('[data-soai-modal-root]', modal.ownerDocument).filter((other) => other !== modal);

const resolveOtherModalOverlays = (modal: Element, include: (other: Element, overlay: HTMLElement) => boolean): HTMLElement[] =>
    resolveOtherModals(modal).flatMap((other) => {
        const overlay = getModalOverlay(other);
        return overlay instanceof HTMLElement && !overlay.classList.contains('u-hidden') && include(other, overlay) ? [overlay] : [];
    });

const resolveExitingModalAnimations = (modal: Element): Animation[] =>
    resolveOtherModals(modal)
        .filter((other) => isPresenceExiting(other))
        .flatMap((other) => [other, getModalContent(other)])
        .flatMap((element) => {
            const animation = element ? resolvePresenceAnimation(element) : null;
            return animation ? [animation] : [];
        });

const handOffModalOverlays = (overlays: readonly HTMLElement[]): number | null => {
    if (!overlays.length) return null;
    let opacity = 0;
    for (const overlay of overlays) {
        opacity += Number(getComputedStyleStrict(overlay).opacity) * (1 - opacity);
        stopPresenceAnimation(overlay);
        dom.addClass(overlay, 'u-hidden');
    }
    return opacity;
};

const prepareModalLayoutState = (modal: Element): void => {
    modal.setAttribute('data-presence-visual-only', '');
    const content = getModalContent(modal);
    dom.removeClass(modal, 'u-hidden');
    if (content) {
        content.setAttribute('data-presence-atomic', '');
        dom.removeClass(content, 'u-hidden');
    }
};

const setModalOpenState = (modal: Element, isOpen: boolean, onClosed?: () => void): Animation[] => {
    const overlay = getModalOverlay(modal);
    const content = getModalContent(modal);
    const layers = [overlay, content].filter((element): element is HTMLElement => element instanceof HTMLElement);
    const action = isOpen ? dom.removeClass : dom.addClass;
    const wasOpen = modal.getAttribute('data-modal-open') === 'true';
    const viewport = modal.getAttribute('data-modal-presentation') === 'viewport';
    const entering = !viewport && isOpen && !wasOpen && modal instanceof HTMLElement;
    const overlayOpacity = entering ? handOffModalOverlays(resolveOtherModalOverlays(modal, (other) => isPresenceExiting(other))) : null;
    const startLayers = entering ? layers.filter((element) => overlayOpacity !== 1 || element !== overlay).map((element) => preparePresenceEnter(element, true, element === overlay && overlayOpacity !== null ? { fromOpacity: overlayOpacity } : {})) : [];
    const start = entering ? prepareEnterWithPresence(modal, true, true) : null;
    const closingWithPresence = !viewport && !isOpen && modal instanceof HTMLElement && (wasOpen || isPresenceExiting(modal));
    const enteringOverlays = closingWithPresence && wasOpen ? resolveOtherModalOverlays(modal, (other, otherOverlay) => other.getAttribute('data-modal-open') === 'true' && isPresenceAnimating(otherOverlay)) : [];
    const receivingOverlay = enteringOverlays.at(-1);
    const handingOffOverlay = receivingOverlay !== undefined && overlay instanceof HTMLElement;

    if (handingOffOverlay) {
        const receivingOpacity = Number(getComputedStyleStrict(receivingOverlay).opacity);
        const transferredOpacity = Number(getComputedStyleStrict(overlay).opacity);
        handOffModalOverlays([overlay]);
        const fromOpacity = receivingOpacity + transferredOpacity * (1 - receivingOpacity);
        if (fromOpacity === 1) stopPresenceAnimation(receivingOverlay);
        else preparePresenceEnter(receivingOverlay, true, { fromOpacity })();
    }
    if (closingWithPresence) {
        if (wasOpen) layers.filter((element) => !handingOffOverlay || element !== overlay).forEach((element) => animatePresenceExit(element, true));
        exitWithPresence(modal, 'flex', () => {
            layers.forEach((element) => stopPresenceAnimation(element));
            if (overlay) dom.addClass(overlay, 'u-hidden');
            if (content) dom.addClass(content, 'u-hidden');
            onClosed?.();
        });
    }

    action(modal, 'u-hidden');
    if (overlay && !closingWithPresence) action(overlay, 'u-hidden');
    if (content && !closingWithPresence) action(content, 'u-hidden');

    if (isOpen) {
        modal.setAttribute('aria-hidden', 'false');
        modal.setAttribute('data-modal-open', 'true');
        if (entering) {
            void modal.offsetHeight;
        }
        return [start?.(), ...startLayers.map((startLayer) => startLayer())].filter((animation): animation is Animation => animation !== null && animation !== undefined);
    } else {
        modal.setAttribute('aria-hidden', 'true');
        modal.removeAttribute('data-modal-open');
        if (!closingWithPresence) onClosed?.();
    }
    return [];
};

const applyBehaviorAttributes = (modal: Element, config: ModalConfig, layoutOverride?: ModalLayoutPreset | undefined): void => {
    modal.setAttribute('data-modal-presentation', config.presentation);
    const content = getModalContent(modal);
    const layout = layoutOverride === undefined ? config : resolveModalLayoutContract(layoutOverride);
    const apply = (element: Element | null): void => {
        if (!element) {
            return;
        }
        element.setAttribute('data-modal-resizable', String(config.resizable));
        element.setAttribute('data-modal-dynamic', String(config.dynamic));
    };
    apply(modal);
    apply(content);

    if (content) {
        content.setAttribute('data-modal-size', layout.size);
    }
};

export { applyBehaviorAttributes, prepareModalLayoutState, resolveExitingModalAnimations, setModalOpenState };
