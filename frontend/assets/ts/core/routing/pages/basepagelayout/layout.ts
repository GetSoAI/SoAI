/* SoAI - Shared routing layout [frontend/assets/ts/core/routing/pages/basepagelayout/layout.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { observeUiViewport } from '@core/layout/uiViewportObservation.ts';
import { PANE_RELAYOUT_EVENT } from '@core/layout/paneRelayout.ts';
import { applyHeaderStatsLayout } from '@core/headerStatsLayout.ts';
import { getCancelAnimationFrame, getComputedStyleStrict, getRequestAnimationFrame, getWindow } from '@core/environment/public.ts';
import { getPageHeaderAnimator } from '@core/animations/service.ts';
import { dom } from '@core/dom/dom.ts';
import { isElementNode } from '@core/typeGuards.ts';
import { applyAdaptiveNumbers } from '@core/ui/adaptiveNumber.ts';
import type { BasePageLayoutState } from '@core/routing/pages/basepagelayout/state.ts';
import { requireCheckerboardService } from '@core/routing/pages/pageDom.ts';
import type { BasePageLayoutHost } from '@core/routing/pages/basepagelayout/contracts.ts';

interface ResponsiveLayoutCallbacks {
    refreshHeaderActionsLayout(): void;
    updateCheckerboard(): void;
    onResponsiveLayout(): void;
}

const queueHeaderStatsFrame = (state: BasePageLayoutState, rerender: () => void): void => {
    if (state.pendingHeaderStatsFrame) return;
    const frame = getRequestAnimationFrame()(() => {
        if (state.pendingHeaderStatsFrame !== frame) return;
        state.pendingHeaderStatsFrame = null;
        rerender();
    });
    state.pendingHeaderStatsFrame = frame;
};

const updateResponsiveLayout = (page: BasePageLayoutHost, state: BasePageLayoutState, callbacks: ResponsiveLayoutCallbacks): void => {
    if (!page.mountScope.admission.isCurrent()) return;
    const contentArea = page.getUI('.page-scrollable') || page.getUI('[data-section]');
    if (!contentArea) {
        callbacks.onResponsiveLayout();
        return;
    }
    const header = page.getUI('.header');
    if (state.layoutResizeObserver && isElementNode(header)) {
        state.layoutResizeObserver.observe(header);
    }
    const headerHeight = header ? measureLayoutBox(header).height : parseFloat(getComputedStyleStrict(dom.getDocumentElement()).getPropertyValue('--layout-top-offset')) || 0;
    page.updateStyles(contentArea, {
        '--header-height': `${headerHeight}px`
    });
    callbacks.refreshHeaderActionsLayout();
    callbacks.updateCheckerboard();
    applyAdaptiveNumbers(contentArea);
    callbacks.onResponsiveLayout();
};

const setupResponsiveLayout = (page: BasePageLayoutHost, state: BasePageLayoutState, callbacks: ResponsiveLayoutCallbacks, scope?: Element): void => {
    if (state.responsiveSetup) {
        return;
    }
    const schedule = (): void => queueResponsiveLayoutUpdate(page, state, callbacks);
    const contentArea = scope ?? page.getUI('.page-scrollable') ?? page.getUI('[data-section]');
    if (!(contentArea instanceof HTMLElement)) throw new Error('Responsive layout requires a page context');
    state.responsiveSetup = true;
    const observer = new ResizeObserver((_entries, deliveredObserver) => {
        if (state.layoutResizeObserver === deliveredObserver) schedule();
    });
    state.layoutResizeObserver = observer;
    try {
        const releaseViewport = observeUiViewport(contentArea, () => {
            if (state.layoutResizeObserver !== observer) return;
            if (state.pendingLayoutFrame !== null) getCancelAnimationFrame()(state.pendingLayoutFrame);
            state.pendingLayoutFrame = null;
            updateResponsiveLayout(page, state, callbacks);
        });
        if (state.layoutResizeObserver !== observer) {
            releaseViewport();
            return;
        }
        state.viewportCleanup = releaseViewport;
        for (const headerSurface of page.queryUI('.page-header-title-section, .page-actions__menu')) {
            observer.observe(headerSurface);
        }
    } catch (error) {
        if (state.layoutResizeObserver === observer) cleanupLayoutState(state, contentArea);
        throw error;
    }
};

const setupHeaderStatsLayout = (page: Pick<BasePageLayoutHost, 'queryUI' | 'trackDisposable' | 'on'>, state: BasePageLayoutState): void => {
    if (state.headerStatsLayouts) {
        return;
    }
    const containers = page.queryUI('.ui-page-header-stats');
    if (!containers || !containers.length) {
        return;
    }
    const apply = (): void => {
        state.headerStatsLayouts?.forEach((layout) => {
            applyHeaderStatsLayout(layout.container);
        });
    };
    const schedule = (): void => queueHeaderStatsFrame(state, apply);
    const layouts = containers.map((container) => {
        if (!isElementNode(container) || !(container instanceof HTMLElement)) {
            throw new Error('Header stats containers must be HTMLElements');
        }
        const resizeObserver = new ResizeObserver(schedule);
        const mutationObserver = new MutationObserver((records) => {
            if (container.dataset['statsSummary'] === 'true') applyHeaderStatsLayout(container);
            else if (records.some((record) => record.type === 'childList')) schedule();
        });
        resizeObserver.observe(container);
        const panel = container.closest('.page-header-panel');
        const titleSection = panel ? dom.resolve('.page-header-title-section', panel) : null;
        if (titleSection) resizeObserver.observe(titleSection);
        mutationObserver.observe(container, { childList: true, subtree: true, characterData: true });
        page.trackDisposable(resizeObserver, () => resizeObserver.disconnect());
        page.trackDisposable(mutationObserver, () => mutationObserver.disconnect());
        return { container };
    });
    state.headerStatsLayouts = layouts;
    const width = getWindow();
    page.on(width, 'resize', schedule);
    page.on(width, PANE_RELAYOUT_EVENT, apply);
    apply();
    schedule();
    layouts.forEach(({ container }) => {
        const checkerboard = requireCheckerboardService();
        const identity = checkerboard.getContainerId(container);
        page.trackDisposable(() => checkerboard.disconnect(identity));
        checkerboard.applyCheckerboard(container, '.ui-page-header-stats__card');
    });
};

const applyHeaderStatsLayoutNow = (page: BasePageLayoutHost, _state: BasePageLayoutState, scope?: Element | null): void => {
    const root = scope ?? page.getUI('[data-section]');
    if (!root) return;
    const containers = (dom.resolveAll('.ui-page-header-stats', root) || []).filter((element): element is HTMLElement => element instanceof HTMLElement);
    if (!containers.length) {
        return;
    }
    containers.forEach((container) => {
        applyHeaderStatsLayout(container);
    });
};

const cleanupLayoutState = (state: BasePageLayoutState, scope: Element | null): void => {
    const cancelFrame = getCancelAnimationFrame();
    if (state.pendingLayoutFrame !== null) {
        cancelFrame(state.pendingLayoutFrame);
    }
    if (state.pendingHeaderActionsFrame !== null) {
        cancelFrame(state.pendingHeaderActionsFrame);
    }
    if (state.pendingHeaderStatsFrame !== null) {
        cancelFrame(state.pendingHeaderStatsFrame);
    }
    state.viewportCleanup?.();
    state.viewportCleanup = null;
    state.layoutResizeObserver?.disconnect();
    state.prefixedSelectObserver?.disconnect();
    state.pendingLayoutFrame = null;
    state.pendingHeaderActionsFrame = null;
    state.pendingHeaderStatsFrame = null;
    state.layoutResizeObserver = null;
    state.prefixedSelectObserver = null;
    state.headerStatsLayouts = null;
    state.responsiveSetup = false;
    const section = scope ? dom.resolve('.page-scrollable', scope) : null;
    if (section instanceof HTMLElement) {
        getPageHeaderAnimator().detach(section);
    }
};

const queueResponsiveLayoutUpdate = (page: BasePageLayoutHost, state: BasePageLayoutState, callbacks: ResponsiveLayoutCallbacks): void => {
    if (state.pendingLayoutFrame === null && page.mountScope.admission.isCurrent()) {
        const frame = getRequestAnimationFrame()(() => {
            if (state.pendingLayoutFrame !== frame) return;
            state.pendingLayoutFrame = null;
            updateResponsiveLayout(page, state, callbacks);
        });
        state.pendingLayoutFrame = frame;
    }
};

export { applyHeaderStatsLayoutNow, cleanupLayoutState, queueResponsiveLayoutUpdate, setupHeaderStatsLayout, setupResponsiveLayout, updateResponsiveLayout };
export type { ResponsiveLayoutCallbacks };
