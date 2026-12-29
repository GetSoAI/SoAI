/* SoAI - Measured pane joins and overlay-aware shell separator presentation [frontend/assets/ts/core/pagepanes/headerPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { dom } from '@core/dom/dom.ts';
import { resolveHTMLElement, syncAttributeValue, syncStyleProperty } from '@core/dom/patching.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { measureViewportBox } from '@core/layout/elementGeometry.ts';
import { resolveShellHeader } from '@core/pagepanes/shellHeaderState.ts';
import { PAGE_EXITING_ATTRIBUTE } from '@core/pageTransitions.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';

const VISIBLE_PAGES = ':scope > .page-pane-outlet > [data-section]:not([hidden])';
const PAGE_HEADER = ':scope > .page-header-panel, :scope > .chat-content-wrapper > .chat-main-container .chat-messages-area > .chat-conversation-header';
const PRESENTATION_TARGET = '.header, .main-content, .page-pane, .page-pane-outlet, [data-section], .page-header-panel, .chat-content-wrapper, .chat-sidebar, .chat-main-container, .chat-conversation-header, .ui-modal, .modal-overlay, .sidebar-backdrop, .page-outlet-overlay';
const MOTION_EVENTS = ['transitionrun', 'transitionend', 'transitioncancel', 'animationstart', 'animationend', 'animationcancel'];
const composeOpacity = (surface: number, overlay: number): number => surface + overlay * (1 - surface);

class PagePaneHeaderPresentation {
    readonly #root: HTMLElement;
    readonly #queue = new AnimationFrameRenderQueue<boolean>({ label: 'PagePaneHeaderPresentation', merge: () => true, render: () => this.#refresh() });
    #panes: readonly HTMLElement[] = [];
    #observer: MutationObserver | null = null;
    #resizeObserver: ResizeObserver | null = null;
    #observed = new Set<Element>();
    readonly #separations = new Map<HTMLElement, number>();
    readonly #panels = new Set<HTMLElement>();
    #awaited = new WeakSet<Animation>();

    constructor(root: HTMLElement) {
        this.#root = root;
    }

    update(panes: readonly HTMLElement[]): void {
        for (const pane of this.#panes) {
            if (!panes.includes(pane)) this.#releasePane(pane);
        }
        this.#panes = [...panes];
        if (panes.length === 0) {
            this.dispose();
            return;
        }
        if (this.#observer === null) {
            this.#observer = new MutationObserver((records) => {
                if (records.some((record) => record.target instanceof Element && (record.target.matches(PRESENTATION_TARGET) || record.target === this.#root.ownerDocument.body || record.target === this.#root.ownerDocument.documentElement))) this.#refresh();
            });
            this.#observer.observe(this.#root.ownerDocument.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'style', 'hidden', 'dir', PAGE_EXITING_ATTRIBUTE, 'data-page-handoff-presentation', 'data-page-outlet-state', 'data-pane-chrome', 'data-pane-held', 'data-pane-focused', 'data-pane-split', 'data-presence-state'] });
            this.#observer.observe(this.#root.ownerDocument.documentElement, { attributes: true, attributeFilter: ['class', 'style', 'dir', 'data-interface-scale', 'data-transition-level'] });
            this.#resizeObserver = new ResizeObserver(this.#schedule);
            this.#root.addEventListener('scroll', this.#onScroll, true);
            for (const event of MOTION_EVENTS) this.#root.ownerDocument.body.addEventListener(event, this.#onMotion);
        }
        this.#refresh();
    }

    dispose(): void {
        this.#observer?.disconnect();
        this.#observer = null;
        this.#resizeObserver?.disconnect();
        this.#resizeObserver = null;
        this.#observed.clear();
        this.#queue.cancel();
        this.#root.removeEventListener('scroll', this.#onScroll, true);
        for (const event of MOTION_EVENTS) this.#root.ownerDocument.body.removeEventListener(event, this.#onMotion);
        for (const pane of this.#panes) this.#releasePane(pane);
        for (const panel of this.#panels) syncAttributeValue(panel, 'data-page-header-joined', null);
        this.#panels.clear();
        this.#panes = [];
        this.#awaited = new WeakSet();
        const header = resolveShellHeader(this.#root);
        if (header !== null) syncStyleProperty(header, '--layout-header-separator-opacity', '');
    }

    #releasePane(pane: HTMLElement): void {
        this.#separations.delete(pane);
        syncAttributeValue(pane, 'data-pane-header-joined', null);
        syncStyleProperty(pane, '--page-pane-header-separator-opacity', '');
    }

    readonly #schedule = (): void => {
        if (this.#observer !== null) this.#queue.schedule(true);
    };

    readonly #onScroll = (event: Event): void => {
        const target = event.target;
        if (!(target instanceof Element) || target.classList.contains('chat-messages-area')) return;
        if (target === this.#root) {
            this.#schedule();
            return;
        }
        for (const panel of this.#panels) {
            if (target.contains(panel)) {
                this.#schedule();
                return;
            }
        }
    };

    readonly #onMotion = (event: Event): void => {
        if (event.target instanceof Element && event.target.matches(PRESENTATION_TARGET)) this.#schedule();
    };

    #motion(element: Element, stop: Element | null = null): Animation[] {
        const motion: Animation[] = [];
        for (let node: Element | null = element; node !== null && node !== stop; node = node.parentElement) motion.push(...node.getAnimations().filter((animation) => Number.isFinite(animation.effect?.getComputedTiming().endTime ?? Infinity) && (animation.playState === 'running' || animation.playState === 'paused')));
        for (const animation of motion) {
            if (this.#awaited.has(animation)) continue;
            this.#awaited.add(animation);
            void Promise.allSettled([animation.finished])
                .then(this.#schedule)
                .catch((error) => errorHandler.error('PagePaneHeaderPresentation', 'Header motion settlement failed', ensureError(error)));
        }
        if (motion.some((animation) => animation.playState === 'running')) this.#schedule();
        return motion;
    }

    #overlayOpacity(element: Element): number {
        this.#motion(element, element.closest('.ui-modal')?.parentElement ?? this.#root);
        return this.#surfaceOpacity(element, this.#root.ownerDocument.body);
    }

    #surfaceOpacity(element: Element, stop: Element): number {
        let opacity = 1;
        for (let node: Element | null = element; node !== null && node !== stop; node = node.parentElement) {
            const style = getComputedStyleStrict(node);
            if (style.display === 'none' || style.visibility === 'hidden') return 0;
            opacity *= Number(style.opacity);
        }
        return clampNumber(opacity, 0, 1);
    }

    #paneSeparation(pane: HTMLElement, headerHeight: number, observed: Set<Element>, panels: Set<HTMLElement>): number {
        const outlet = dom.resolve(':scope > .page-pane-outlet', pane);
        if (outlet) observed.add(outlet);
        const errorOverlay = outlet ? dom.resolve(':scope > .page-outlet-overlay.is-error:not([hidden])', outlet) : null;
        let separation = 1;
        let moving = false;
        for (const page of dom.resolveAll(VISIBLE_PAGES, pane)) {
            observed.add(page);
            const panel = resolveHTMLElement(PAGE_HEADER, page);
            const motion = this.#motion(panel ?? page, pane);
            if (!panel) continue;
            panels.add(panel);
            observed.add(panel);
            const panelSeparation = this.#panelSeparation(panel, pane, headerHeight);
            moving ||= panelSeparation !== 0 && motion.some((animation) => !(animation instanceof CSSTransition || animation instanceof CSSAnimation));
            separation *= 1 - (1 - panelSeparation) * this.#surfaceOpacity(panel, pane);
        }
        if (moving) return this.#separations.get(pane) ?? separation;
        return composeOpacity(separation, errorOverlay ? this.#overlayOpacity(errorOverlay) : 0);
    }

    #panelSeparation(panel: HTMLElement, pane: HTMLElement, headerHeight: number): number {
        const chrome = pane.getAttribute('data-pane-chrome') === 'true' ? dom.resolve(':scope > .page-pane-chrome', pane) : null;
        const row = measureViewportBox(pane).top + headerHeight + (chrome ? measureViewportBox(chrome).height : 0);
        const bounds = measureViewportBox(panel);
        const wrapper = panel.classList.contains('chat-conversation-header') ? panel.closest('.chat-content-wrapper') : null;
        const wrapperBounds = wrapper ? measureViewportBox(wrapper) : bounds;
        const viewport = wrapper ? panel.parentElement : null;
        const surface = viewport && panel.offsetWidth === viewport.clientWidth ? measureViewportBox(viewport) : bounds;
        const inlineGap = Math.max(0, surface.left - wrapperBounds.left, wrapperBounds.right - surface.right);
        const style = getComputedStyleStrict(panel);
        const visible = style.display !== 'none' && style.visibility !== 'hidden';
        const joined = visible && bounds.width > 0 && bounds.top < row + 1 && bounds.bottom > row && inlineGap <= 1;
        syncAttributeValue(panel, 'data-page-header-joined', String(joined));
        if (joined) return 0;
        if (!visible || bounds.width <= 0 || bounds.height <= 0) return 1;
        const gap = Math.max(0, row - bounds.bottom, bounds.top - row, inlineGap);
        return clampNumber(gap / headerHeight, 0, 1);
    }

    #refresh(): void {
        if (this.#observer === null) return;
        const header = resolveShellHeader(this.#root);
        const headerHeight = header ? measureViewportBox(header).height : 0;
        if (header === null || headerHeight <= 0) return;
        const observed = new Set<Element>([header, this.#root, ...this.#panes]);
        const panels = new Set<HTMLElement>();
        for (const pane of this.#panes) {
            const separation = this.#paneSeparation(pane, headerHeight, observed, panels);
            this.#separations.set(pane, separation);
            syncAttributeValue(pane, 'data-pane-header-joined', separation === 0 ? 'true' : null);
            syncStyleProperty(pane, '--page-pane-header-separator-opacity', String(separation));
        }
        for (const panel of this.#panels) {
            if (!panels.has(panel)) syncAttributeValue(panel, 'data-page-header-joined', null);
        }
        this.#panels.clear();
        for (const panel of panels) this.#panels.add(panel);
        let overlayOpacity = 0;
        for (const overlay of dom.resolveAll('.ui-modal:not([data-modal-presentation="viewport"]) > .modal-overlay, .sidebar-backdrop', this.#root.ownerDocument)) overlayOpacity = composeOpacity(overlayOpacity, this.#overlayOpacity(overlay));
        const focused = this.#panes.find((pane) => pane.getAttribute('data-pane-focused') === 'true');
        const chrome = this.#root.getAttribute('data-pane-split') === 'true' || this.#panes.some((pane) => !pane.hidden && pane.getAttribute('data-pane-held') !== 'gone' && pane.getAttribute('data-pane-chrome') === 'true');
        const separation = chrome ? 0 : focused ? (this.#separations.get(focused) ?? 1) : 1;
        syncStyleProperty(header, '--layout-header-separator-opacity', String(composeOpacity(separation, overlayOpacity)));
        for (const element of this.#observed) {
            if (!observed.has(element)) this.#resizeObserver?.unobserve(element);
        }
        for (const element of observed) {
            if (!this.#observed.has(element)) this.#resizeObserver?.observe(element);
        }
        this.#observed = observed;
    }
}

export { PagePaneHeaderPresentation };
