/* SoAI - Shared scrolling primitives [frontend/assets/ts/core/scroll.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getPageHeaderAnimator } from '@core/animations/service.ts';
import { measureLayoutBox, measureLayoutViewport, type GeometryBox } from '@core/layout/elementGeometry.ts';
import { dom, resolveAll } from '@core/dom/dom.ts';
import { cancelScrollRestore } from '@core/dom/state.ts';
import { getMatchMedia, getScrollTo, getWindow } from '@core/environment/public.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { createGlobalPresentationOwner } from '@core/presentationOwner.ts';
import { createHeaderActionController, type HeaderActionController } from '@core/headerActionBus.ts';
import { HEADER_ACTION_IDS } from '@core/headeractions/constants.ts';
import { onFocusedNavigation } from '@core/navigationEvents.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { isFunction } from '@core/typeGuards.ts';
import { throttle } from '@core/primitives/timing.ts';

if (!isFunction(ResourceTracker)) {
    throw new Error('ResourceTracker must load before scroll module');
}

interface ScrollIntoViewOptions {
    behavior?: ScrollBehavior;
    block?: ScrollLogicalPosition;
    inline?: ScrollLogicalPosition;
}

const resolveScrollBehavior = (behavior?: ScrollBehavior): ScrollBehavior => {
    if (behavior === 'instant') return behavior;
    const query = getMatchMedia()('(prefers-reduced-motion: reduce)');
    if (!query || typeof query.matches !== 'boolean') throw new Error('matchMedia must return a MediaQueryList with matches property');
    return query.matches ? 'auto' : (behavior ?? 'smooth');
};

const SCROLL_END_POSITION = Number.MAX_SAFE_INTEGER;

const scrollElementIntoView = (target: Element, options: ScrollIntoViewOptions = {}): void => {
    if (!target || !isFunction(target.scrollIntoView)) {
        throw new Error('scrollElementIntoView target must provide scrollIntoView');
    }
    const behavior = resolveScrollBehavior(options.behavior);
    const block = options.block ?? 'nearest';
    for (let ancestor: Element | null = target; ancestor !== null; ancestor = ancestor.parentElement) {
        cancelScrollRestore(ancestor, 'top');
        cancelScrollRestore(ancestor, 'left');
    }
    target.scrollIntoView({ ...options, behavior, block });
};

const scrollElementTo = (target: HTMLElement, options: ScrollToOptions): void => {
    const behavior = resolveScrollBehavior(options.behavior);
    if (options.top !== undefined) cancelScrollRestore(target, 'top');
    if (options.left !== undefined) cancelScrollRestore(target, 'left');
    target.scrollTo({ ...options, behavior });
};

const calculateScrollTopForBand = (scroller: { viewportTop: number; viewportHeight: number; scrollTop: number; scrollHeight: number }, rectangle: Pick<GeometryBox, 'top' | 'height'>, options: { topInset?: number; bottomInset?: number; onlyIfOutside?: boolean; oversizedPlacement?: 'center' | 'start' } = {}): number => {
    const bandTop = scroller.viewportTop + Math.max(0, options.topInset ?? 0);
    const bandHeight = Math.max(0, scroller.viewportHeight - Math.max(0, options.topInset ?? 0) - Math.max(0, options.bottomInset ?? 0));
    const maxScrollTop = Math.max(0, scroller.scrollHeight - scroller.viewportHeight);
    const currentTop = Math.max(0, Math.min(scroller.scrollTop, maxScrollTop));
    if (bandHeight === 0 || (options.onlyIfOutside === true && rectangle.top >= bandTop && rectangle.top + rectangle.height <= bandTop + bandHeight)) return currentTop;
    const alignmentOffset = options.oversizedPlacement === 'start' && rectangle.height > bandHeight ? 0 : (bandHeight - rectangle.height) / 2;
    const targetTop = scroller.scrollTop + rectangle.top - bandTop - alignmentOffset;
    return Math.max(0, Math.min(targetTop, maxScrollTop));
};

const scrollElementToScrollerCenter = (scroller: HTMLElement, target: HTMLElement, options: { behavior?: ScrollBehavior } = {}): void => {
    const scrollerRect = measureLayoutBox(scroller);
    const targetRect = measureLayoutBox(target);
    const top = calculateScrollTopForBand({ viewportTop: scrollerRect.top, viewportHeight: scroller.clientHeight, scrollTop: scroller.scrollTop, scrollHeight: scroller.scrollHeight }, targetRect);
    scrollElementTo(scroller, { ...options, top });
};

class ScrollToTop {
    readonly #presentationOwner = createGlobalPresentationOwner('ScrollToTop');
    readonly #readContentRoot: () => Element | null;
    threshold: number;
    isVisible: boolean;
    isMobile: boolean;
    scrollHandler: (() => void) | null;
    scrollableElements: Set<HTMLElement>;
    resources: ResourceTracker;
    actionContextId: string;
    handleActionInvoke: () => void;
    actionController: HeaderActionController;
    navigationUnsubscribe: (() => void) | null;
    mediaQueryListenerAttached: boolean;
    modalListenersAttached: boolean;

    constructor(readContentRoot: () => Element | null) {
        this.#readContentRoot = readContentRoot;
        this.threshold = 300;
        this.isVisible = false;
        this.isMobile = false;
        this.scrollHandler = null;
        this.scrollableElements = new Set();
        this.resources = new ResourceTracker();
        this.actionContextId = HEADER_ACTION_IDS.scrollToTop;
        this.handleActionInvoke = () => {
            this.scrollToTop();
        };
        this.actionController = createHeaderActionController({
            owner: this.#presentationOwner,
            actionId: HEADER_ACTION_IDS.scrollToTop,
            contextId: this.actionContextId
        });
        this.navigationUnsubscribe = null;
        this.mediaQueryListenerAttached = false;
        this.modalListenersAttached = false;
    }

    initialize(): void {
        this.actionController.update({
            visible: false,
            onClick: this.handleActionInvoke
        });

        this.checkMobileState();
        this.setupMediaQuery();
        this.setupModalListeners();
        this.setupNavigationListener();

        if (this.isMobile) return;

        this.attachScrollListeners();
        this.checkScrollPosition();
    }

    setupNavigationListener(): void {
        if (this.navigationUnsubscribe) {
            return;
        }
        const startUnsubscribe = onFocusedNavigation(
            () => {
                this.hideButton();
            },
            { phase: 'start' }
        );
        const completeUnsubscribe = onFocusedNavigation(() => {
            this.hideButton();
            if (!this.isMobile) {
                this.resources.requestAnimationFrame(() => {
                    this.registerScrollableElements();
                    this.checkScrollPosition();
                });
            }
        });
        this.navigationUnsubscribe = () => {
            startUnsubscribe();
            completeUnsubscribe();
        };
    }

    setupModalListeners(): void {
        if (this.modalListenersAttached) {
            return;
        }
        this.modalListenersAttached = true;
        const documentRef = dom.getDocument();
        this.resources.addEventListener(documentRef, 'core.modal.open', () => {
            this.hideButton();
        });
        this.resources.addEventListener(documentRef, 'core.modal.close', () => {
            if (!this.isMobile) {
                this.resources.requestAnimationFrame(() => this.checkScrollPosition());
            }
        });
    }

    attachScrollListeners(): void {
        if (this.scrollHandler) {
            return;
        }
        this.scrollHandler = throttle(() => this.checkScrollPosition(), 100);
        const windowRef = getWindow();
        this.resources.addEventListener(windowRef, 'scroll', this.scrollHandler, { passive: true });
        this.registerScrollableElements();
    }

    cleanupDetachedElements(): void {
        if (!this.scrollableElements.size) {
            return;
        }
        Array.from(this.scrollableElements)
            .filter((element) => !element.isConnected)
            .forEach((element) => {
                if (this.scrollHandler) {
                    this.resources.removeEventListener(element, 'scroll', this.scrollHandler, { passive: true });
                }
                this.scrollableElements.delete(element);
            });
    }

    registerScrollableElements(): void {
        const scrollHandler = this.scrollHandler;
        if (!scrollHandler) {
            return;
        }

        this.cleanupDetachedElements();

        const content = this.#readContentRoot();
        if (!content) return;
        resolveAll('.page-scrollable', content).forEach((element: Element) => {
            if (!(element instanceof HTMLElement)) {
                errorHandler.warn('Scroll', 'Expected .page-scrollable to resolve to an HTMLElement', element);
                return;
            }
            if (this.scrollableElements.has(element)) {
                return;
            }
            this.resources.addEventListener(element, 'scroll', scrollHandler, { passive: true });
            this.scrollableElements.add(element);
        });
    }

    getTrackedScrollableElements(): HTMLElement[] {
        this.cleanupDetachedElements();
        const content = this.#readContentRoot();
        return Array.from(this.scrollableElements).filter((element) => content?.contains(element));
    }

    checkMobileState(): void {
        this.isMobile = measureLayoutViewport().width <= 319;
    }

    setupMediaQuery(): void {
        if (this.mediaQueryListenerAttached) {
            return;
        }
        this.mediaQueryListenerAttached = true;
        const synchronize = (): void => {
            this.checkMobileState();
            if (this.isMobile) {
                this.hideButton();
            } else {
                this.attachScrollListeners();
                this.checkScrollPosition();
            }
        };
        const windowRef = getWindow();
        this.resources.addEventListener(windowRef, 'resize', synchronize);
        this.resources.addEventListener(windowRef, INTERFACE_SCALE_CHANGED_EVENT, synchronize);
    }

    checkScrollPosition(): void {
        if (this.isScrollTopActionSuppressed()) {
            if (this.isVisible) {
                this.hideButton();
            }
            return;
        }
        const scrollTop = this.getCurrentScrollTop();
        const shouldShow = scrollTop > this.threshold;

        if (shouldShow && !this.isVisible) {
            this.showButton();
        } else if (!shouldShow && this.isVisible) {
            this.hideButton();
        }
    }

    getCurrentScrollTop(): number {
        const windowRef = getWindow();
        const { scrollY } = windowRef;
        const root = dom.getDocument().scrollingElement;
        const windowScroll = Number.isFinite(scrollY) ? Math.max(0, scrollY) : Math.max(0, root?.scrollTop ?? 0);

        const tracked = this.getTrackedScrollableElements();
        if (!tracked.length) {
            return windowScroll;
        }
        const maxElementScroll = Math.max(0, ...tracked.map((element) => element.scrollTop));
        return Math.max(windowScroll, maxElementScroll);
    }

    isScrollTopActionSuppressed(): boolean {
        const documentRef = dom.getDocument();
        if (documentRef.body?.dataset['scrollTopAction'] === 'disabled') {
            return true;
        }
        if (documentRef.body?.classList.contains('scroll-top-action-disabled')) {
            return true;
        }
        return resolveAll('.ui-modal:not(.u-hidden)', documentRef).some((element) => element instanceof HTMLElement && element.isConnected);
    }

    private scrollToTop(): void {
        const scrollTo = getScrollTo();
        scrollTo({ top: 0, behavior: resolveScrollBehavior() });

        this.getTrackedScrollableElements().forEach((element) => {
            if (element.scrollTop > 0) {
                getPageHeaderAnimator().reveal(element);
                element.scrollTo({ top: 0, behavior: resolveScrollBehavior() });
            }
        });
    }

    showButton(): void {
        if (this.isScrollTopActionSuppressed()) {
            return;
        }
        this.isVisible = true;
        this.actionController.show({
            onClick: this.handleActionInvoke
        });
    }

    hideButton(): void {
        this.isVisible = false;
        this.actionController.update({
            visible: false,
            onClick: this.handleActionInvoke
        });
    }
}

let scrollModuleInstance: ScrollToTop | null = null;

const getScrollModule = (readContentRoot: () => Element | null): ScrollToTop => {
    if (!scrollModuleInstance) {
        scrollModuleInstance = new ScrollToTop(readContentRoot);
    }
    return scrollModuleInstance;
};

export { SCROLL_END_POSITION, ScrollToTop, calculateScrollTopForBand, getScrollModule, scrollElementIntoView, scrollElementTo, scrollElementToScrollerCenter };
