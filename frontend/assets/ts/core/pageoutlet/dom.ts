/* SoAI - Shared page outlet DOM contracts [frontend/assets/ts/core/pageoutlet/dom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { exitWithPresence, isPresenceExiting, setPresenceHidden } from '@core/animations/presence/public.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { dom, resolve } from '@core/dom/dom.ts';
import { i18n } from '@core/i18n/index.ts';
import { isHTMLElement, isString } from '@core/typeGuards.ts';
import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';
import type { PageOutletOverlayElements, PageOutletStateOptions } from '@core/pageoutlet/types.ts';

const PAGE_OUTLET_DELAYED_LOADING_CLASS = 'is-loading-delayed';

const resolveContainer = (target: HTMLElement | string): HTMLElement => {
    if (isHTMLElement(target)) {
        return target;
    }
    if (!isString(target)) {
        throw new Error('PageOutlet requires a container target');
    }

    const trimmed = target.trim();
    if (!trimmed) {
        throw new Error('PageOutlet requires a valid container selector');
    }

    const scope = dom.getDocument();
    const direct = trimmed.startsWith('#') || trimmed.startsWith('.') ? resolve(trimmed, scope) : null;
    if (isHTMLElement(direct)) {
        return direct;
    }

    const withHash = resolve(`#${trimmed}`, scope);
    if (isHTMLElement(withHash)) {
        return withHash;
    }

    throw new Error('PageOutlet could not resolve the container element');
};

const requirePageOutletContainer = (container: HTMLElement | null): HTMLElement => {
    if (!container) {
        throw new Error('PageOutlet requires a container before performing this action');
    }
    return container;
};

const createOverlayElements = (container: HTMLElement, overlayAddRetryListener: (button: HTMLButtonElement) => void): PageOutletOverlayElements => {
    const doc = container.ownerDocument ?? dom.getDocument();
    const overlay = doc.createElement('div');
    overlay.className = 'page-outlet-overlay';
    overlay.setAttribute('data-presence', '');
    overlay.setAttribute('data-presence-atomic', '');
    overlay.setAttribute('data-presence-visual-only', '');
    overlay.dataset['pageOutletSlot'] = 'overlay';
    overlay.setAttribute('aria-live', 'polite');
    overlay.hidden = true;

    const panel = doc.createElement('div');
    panel.className = 'page-outlet-overlay-panel';
    panel.setAttribute('data-presence-morph', '');

    const spinner = doc.createElement('div');
    spinner.className = 'page-outlet-overlay-spinner';
    spinner.setAttribute('aria-hidden', 'true');

    const label = doc.createElement('p');
    label.className = 'page-outlet-overlay-label';

    const detail = doc.createElement('p');
    detail.className = 'page-outlet-overlay-detail';

    const action = doc.createElement('button');
    action.type = 'button';
    action.className = 'ui-button ui-variant-accent page-outlet-overlay-action u-hidden';
    action.hidden = true;
    action.textContent = '';

    panel.append(spinner, label, detail, action);
    overlay.append(panel);
    container.append(overlay);
    overlayAddRetryListener(action);

    return {
        overlay,
        spinner,
        overlayLabel: label,
        overlayDetail: detail,
        overlayAction: action
    };
};

const showOverlay = (overlayElements: PageOutletOverlayElements, mode: 'loading' | 'error', label: string | null, detail: string | null, showRetryAction: boolean, delayed: boolean): void => {
    const { overlay, overlayLabel, overlayDetail, overlayAction } = overlayElements;
    overlay.classList.remove('u-hidden', 'is-error', 'is-loading', PAGE_OUTLET_DELAYED_LOADING_CLASS);
    overlay.classList.add(mode === 'error' ? 'is-error' : 'is-loading');
    overlay.classList.toggle(PAGE_OUTLET_DELAYED_LOADING_CLASS, mode === 'loading' && delayed);
    setAriaBusy(overlay, mode === 'loading');
    overlayLabel.textContent = label ?? '';
    overlayDetail.textContent = mode === 'error' ? (detail ?? '') : '';
    overlayDetail.classList.remove('form-disclaimer', 'form-disclaimer-error');
    if (mode === 'loading' && detail) {
        overlayDetail.textContent = detail;
        overlayDetail.classList.add('form-disclaimer', 'form-disclaimer-error');
    }

    overlayAction.classList.toggle('u-hidden', !showRetryAction);
    overlayAction.hidden = !showRetryAction;
    if (showRetryAction) {
        overlayAction.textContent = i18n.t('pageOutlet.retry');
    }
    setPresenceHidden(overlay, false, { animate: !delayed, visualOnly: true });
    overlayElements.setSpinnerActive?.(mode === 'loading' && !delayed);
};

const hideOverlay = (overlayElements: PageOutletOverlayElements | null): void => {
    if (!overlayElements) {
        return;
    }
    const { overlay, overlayLabel, overlayDetail, overlayAction } = overlayElements;
    if (overlay.hidden || isPresenceExiting(overlay)) return;
    const opacity = Number.parseFloat(getComputedStyleStrict(overlay).opacity);
    exitWithPresence(
        overlay,
        null,
        () => {
            overlay.classList.remove('is-error', 'is-loading', PAGE_OUTLET_DELAYED_LOADING_CLASS);
            overlay.hidden = true;
            overlayElements.setSpinnerActive?.(false);
            overlay.classList.add('u-hidden');
            overlayLabel.textContent = '';
            overlayDetail.textContent = '';
            overlayDetail.classList.remove('form-disclaimer', 'form-disclaimer-error');
            overlayAction.textContent = '';
            overlayAction.hidden = true;
            overlayAction.classList.add('u-hidden');
        },
        Number.isFinite(opacity) ? { fromOpacity: opacity } : {}
    );
};

interface PageOutletDomStateOptions extends PageOutletStateOptions {
    state: string;
    container: HTMLElement;
    overlayElements: PageOutletOverlayElements | null;
    ensureOverlay: () => PageOutletOverlayElements;
    hasRetryHandler: boolean;
}

const setPageOutletState = ({ state, label = null, detail = null, delayed = false, showLoadingOverlay = true, container, overlayElements, ensureOverlay, hasRetryHandler }: PageOutletDomStateOptions): void => {
    if (state && state !== 'ready') {
        container.dataset['pageOutletState'] = state;
    } else {
        delete container.dataset['pageOutletState'];
    }

    setAriaBusy(container, state === 'loading');
    if (state === 'loading' && showLoadingOverlay) {
        showOverlay(ensureOverlay(), 'loading', label, detail, false, delayed);
        return;
    }

    if (state === 'error') {
        showOverlay(ensureOverlay(), 'error', label, detail, hasRetryHandler, false);
        return;
    }

    delete container.dataset['routeSkeleton'];
    hideOverlay(overlayElements);
};

export { createOverlayElements, hideOverlay, requirePageOutletContainer, resolveContainer, setPageOutletState, showOverlay, PAGE_OUTLET_DELAYED_LOADING_CLASS };
