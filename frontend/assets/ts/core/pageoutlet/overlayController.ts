/* SoAI - Shared page outlet overlay controller [frontend/assets/ts/core/pageoutlet/overlayController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { resolveErrorState } from '@core/pageoutlet/actions.ts';
import { PAGE_OUTLET_DELAYED_LOADING_CLASS, createOverlayElements, requirePageOutletContainer, setPageOutletState } from '@core/pageoutlet/dom.ts';
import type { PageOutletOverlayElements, PageOutletRetryHandler, PageOutletStateOptions } from '@core/pageoutlet/types.ts';
import { isFunction, isString } from '@core/typeGuards.ts';
import { i18n } from '@core/i18n/index.ts';
import { SpinnerTrailRenderer } from '@core/pageoutlet/spinner/SpinnerTrailRenderer.ts';
import { isPresenceExiting } from '@core/animations/presence/public.ts';

class PageOutletOverlayController {
    #resources: ResourceTracker;
    #container: HTMLElement | null = null;
    #overlayElements: PageOutletOverlayElements | null = null;
    #retryHandler: PageOutletRetryHandler | null = null;
    #state: string = 'idle';
    #settledState: { state: string; options: PageOutletStateOptions } = { state: 'idle', options: {} };
    #spinnerWorkerUrl: string | undefined;
    #spinnerRenderer: SpinnerTrailRenderer | null = null;
    readonly #onStateChanged: (() => void) | undefined;

    constructor(options: { resources: ResourceTracker; spinnerWorkerUrl?: string | undefined; onStateChanged?: (() => void) | undefined }) {
        this.#resources = options.resources;
        this.#spinnerWorkerUrl = options.spinnerWorkerUrl;
        this.#onStateChanged = options.onStateChanged;
    }

    setRetryHandler(handler: PageOutletRetryHandler | null): void {
        this.#retryHandler = isFunction(handler) ? handler : null;
    }

    setContainer(container: HTMLElement): void {
        this.#container = container;
        this.#ensureOverlay();
    }

    getState(): string {
        return this.#state;
    }

    setSkeleton(route: string): void {
        if (!isString(route) || !route.trim()) throw new Error('PageOutlet skeleton requires a route identifier');
        requirePageOutletContainer(this.#container).dataset['routeSkeleton'] = route.trim();
        this.setState('loading', { label: i18n.t('pageOutlet.loading') });
    }

    applyErrorState(error: Error): void {
        const state = resolveErrorState(error);
        const current = this.#settledState.options;
        if (this.#state === 'error' && current.label === state.label && current.detail === state.detail) return;
        this.setState('error', state);
    }

    restoreSettledState(): void {
        const { state, options } = this.#settledState;
        if (this.#state === state) return;
        this.setState(state, options);
    }

    setState(state: string, { label = null, detail = null, delayed = false, showLoadingOverlay = true }: PageOutletStateOptions = {}): void {
        const container = requirePageOutletContainer(this.#container);
        this.#state = state;
        if (state !== 'loading') this.#settledState = { state, options: { label, detail, delayed } };
        setPageOutletState({
            state,
            label,
            detail,
            delayed,
            showLoadingOverlay,
            container,
            overlayElements: this.#overlayElements,
            ensureOverlay: () => this.#ensureOverlay(),
            hasRetryHandler: isFunction(this.#retryHandler)
        });
        this.#onStateChanged?.();
    }

    #ensureOverlay(): PageOutletOverlayElements {
        const container = requirePageOutletContainer(this.#container);
        const existing = this.#overlayElements;
        if (existing && existing.overlay.isConnected && existing.overlay.parentElement === container) {
            return existing;
        }
        const overlayElements: PageOutletOverlayElements = createOverlayElements(container, (button: HTMLButtonElement): void => {
            this.#resources.addEventListener(button, 'click', () => {
                const handler = this.#retryHandler;
                if (isFunction(handler)) {
                    handler();
                }
            });
        });
        if (this.#spinnerRenderer) {
            this.#spinnerRenderer.dispose();
            this.#resources.untrack(this.#spinnerRenderer);
            this.#spinnerRenderer = null;
        }
        if (this.#spinnerWorkerUrl) {
            const renderer = this.#resources.track(new SpinnerTrailRenderer(overlayElements.spinner, this.#spinnerWorkerUrl));
            const { overlay } = overlayElements;
            overlayElements.setSpinnerActive = (active) => renderer.setLoading(active);
            this.#resources.addEventListener(overlay, 'animationstart', (event) => {
                if (event.target === overlay && overlay.classList.contains(PAGE_OUTLET_DELAYED_LOADING_CLASS) && !isPresenceExiting(overlay)) renderer.setLoading(true);
            });
            this.#spinnerRenderer = renderer;
        }
        this.#overlayElements = overlayElements;
        return overlayElements;
    }
}

export { PageOutletOverlayController };
