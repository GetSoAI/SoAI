/* SoAI - Charts feature chart filters events [frontend/assets/ts/features/charts/chartfilters/events.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { exitWithPresence, isPresenceExiting, prepareEnterWithPresence } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { measureUiViewport, measureUiViewportBox } from '@core/layout/elementGeometry.ts';
import { observeUiViewport } from '@core/layout/uiViewportObservation.ts';
import { clearPageActionsMenuPosition, MENU_VIEWPORT_GAP_PX, syncPageActionsMenuPosition } from '@core/pageActionsMenuPosition.ts';
import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { bindMenuDismissal } from '@core/menuDismissal.ts';
import { FILTER_ICON_NAMES, resolveIconMarkup } from '@features/charts/chartfilters/constants.ts';
import { buildCompactSummaryText } from '@features/charts/chartfilters/dom.ts';
import type { ChartFiltersElements, ChartFiltersState, FilterType, InternalChartFiltersConfig } from '@features/charts/chartfilters/types.ts';

interface ChartFiltersCompactModeContext {
    container: HTMLElement;
    state: ChartFiltersState;
    config: InternalChartFiltersConfig;
    elements: ChartFiltersElements;
    resources: ResourceTracker;
    getFilterLabel: (type: FilterType) => string;
    formatTimeRange: (minutes: number) => string;
}

interface ChartFiltersCompactModeState {
    compact: boolean | null;
    retired: boolean;
    triggerClickDisposer: (() => void) | null;
    compactChangeDisposer: (() => void) | null;
    dismissalDisposer: (() => void) | null;
}

interface ChartFiltersFullscreenContext {
    container: HTMLElement;
    fullscreenTarget: string | Element | null;
    button: HTMLButtonElement | null;
}

const createCompactModeState = (): ChartFiltersCompactModeState => ({
    compact: null,
    retired: false,
    triggerClickDisposer: null,
    compactChangeDisposer: null,
    dismissalDisposer: null
});

const updateCompactSummary = (context: ChartFiltersCompactModeContext): void => {
    if (!context.elements.compactTrigger) {
        return;
    }
    const summaryHost = dom.resolve('.chart-filters-trigger-summary', context.elements.compactTrigger);
    const summaryText = buildCompactSummaryText({
        state: context.state,
        config: {
            showChartType: context.config.showChartType,
            showCategory: context.config.showCategory,
            showTimeRange: context.config.showTimeRange
        },
        categories: context.config.categories,
        formatTimeRange: context.formatTimeRange
    });
    if (summaryHost instanceof HTMLElement) {
        summaryHost.textContent = summaryText;
    }
};

const syncCompactPanelPosition = (context: ChartFiltersCompactModeContext): void => {
    const panel = context.elements.compactPanel;
    const trigger = context.elements.compactTrigger;
    if (!panel || !trigger || trigger.getAttribute('aria-expanded') !== 'true') return;
    const bounds = measureUiViewportBox(context.container);
    clearPageActionsMenuPosition(panel);
    dom.setStyle(panel, '--chart-filters-panel-max-height', `${Math.max(0, bounds.height - MENU_VIEWPORT_GAP_PX * 2)}px`);
    dom.flush();
    syncPageActionsMenuPosition(panel, trigger, { bounds });
    dom.flush();
};

const closeCompactPanel = (context: ChartFiltersCompactModeContext, state: ChartFiltersCompactModeState, restoreFocus = true): void => {
    if (state.dismissalDisposer) {
        state.dismissalDisposer();
        state.dismissalDisposer = null;
    }
    const activeElement = context.container.ownerDocument.activeElement;
    if (restoreFocus && !state.retired && activeElement && context.elements.compactPanel?.contains(activeElement) && state.compact) {
        context.elements.compactTrigger?.focus();
        if (state.retired) return;
    }
    context.elements.compactPanel?.setAttribute('data-open', 'false');
    context.elements.compactTrigger?.setAttribute('aria-expanded', 'false');
    const panel = context.elements.compactPanel;
    if (panel && context.container.dataset['compactFilters'] === 'true' && context.container.dataset['filtersPanelOpen'] === 'true') {
        panel.setAttribute('data-presence-atomic', '');
        exitWithPresence(panel, null, () => {
            context.container.dataset['filtersPanelOpen'] = 'false';
            panel.removeAttribute('data-presence-atomic');
            clearPageActionsMenuPosition(panel);
        });
    } else {
        panel?.removeAttribute('data-presence-atomic');
        if (panel) clearPageActionsMenuPosition(panel);
        context.container.dataset['filtersPanelOpen'] = 'false';
    }
};

const openCompactPanel = (context: ChartFiltersCompactModeContext, state: ChartFiltersCompactModeState): void => {
    const panel = context.elements.compactPanel;
    if (panel) prepareEnterWithPresence(panel, isPresenceExiting(panel), true)();
    panel?.removeAttribute('data-presence-atomic');
    context.container.dataset['filtersPanelOpen'] = 'true';
    panel?.setAttribute('data-open', 'true');
    context.elements.compactTrigger?.setAttribute('aria-expanded', 'true');
    state.dismissalDisposer?.();
    state.dismissalDisposer = bindMenuDismissal({ documentRef: context.container.ownerDocument, elements: () => [context.elements.compactPanel, context.elements.compactTrigger], isOpen: () => context.elements.compactTrigger?.getAttribute('aria-expanded') === 'true', dismiss: () => closeCompactPanel(context, state, false) });
    syncCompactPanelPosition(context);
};

const toggleCompactPanel = (context: ChartFiltersCompactModeContext, state: ChartFiltersCompactModeState): void => {
    if (context.elements.compactTrigger?.getAttribute('aria-expanded') === 'true') closeCompactPanel(context, state);
    else openCompactPanel(context, state);
};

const bindCompactTrigger = (context: ChartFiltersCompactModeContext, state: ChartFiltersCompactModeState): void => {
    if (state.triggerClickDisposer) {
        state.triggerClickDisposer();
        state.triggerClickDisposer = null;
    }
    if (context.elements.compactTrigger) {
        state.triggerClickDisposer = context.resources.addEventListener(context.elements.compactTrigger, 'click', () => toggleCompactPanel(context, state));
    }
};

const unbindCompactTrigger = (state: ChartFiltersCompactModeState): void => {
    if (state.triggerClickDisposer) {
        state.triggerClickDisposer();
        state.triggerClickDisposer = null;
    }
};

const setupCompactMode = (context: ChartFiltersCompactModeContext, state: ChartFiltersCompactModeState): void => {
    bindCompactTrigger(context, state);
    context.resources.addEventListener(context.container, 'keydown', (event: Event) => {
        if (event instanceof KeyboardEvent && event.key === 'Escape' && context.elements.compactTrigger?.getAttribute('aria-expanded') === 'true') {
            event.stopPropagation();
            closeCompactPanel(context, state);
        }
    });
    const breakpointExclusive = Math.max(0, Math.round(context.config.compactBreakpoint) - 1);
    const synchronize = (): void => {
        if (state.retired) return;
        const compact = context.config.compactMode === 'always' || measureUiViewport(context.container).width <= breakpointExclusive;
        if (state.compact === compact) {
            if (compact) syncCompactPanelPosition(context);
            return;
        }
        const panel = context.elements.compactPanel;
        const activeElement = context.container.ownerDocument.activeElement;
        const focusedPanel = activeElement !== null && panel?.contains(activeElement) === true;
        const focusedTrigger = activeElement === context.elements.compactTrigger;
        if (panel) prepareEnterWithPresence(panel, false)();
        state.compact = compact;
        syncAttributeValue(context.container, 'data-compact-filters', String(compact));
        panel?.classList.toggle('soai-dropdown-menu', compact);
        if (compact) {
            updateCompactSummary(context);
            if (focusedPanel) openCompactPanel(context, state);
            return;
        }
        context.container.dataset['filtersPanelOpen'] = 'false';
        closeCompactPanel(context, state);
        if (focusedTrigger && panel) {
            const target = dom.resolveAll('button, select, input, [tabindex="0"]', panel).find((element) => element instanceof HTMLElement && !element.closest('.chart-filter--hidden') && isAvailableFocusTarget(element));
            if (target instanceof HTMLElement) target.focus();
        }
    };
    if (context.config.compactMode === 'always') synchronize();
    const releaseViewport = observeUiViewport(context.container, synchronize);
    if (state.retired) releaseViewport();
    else state.compactChangeDisposer = releaseViewport;
};

const disposeCompactMode = (context: ChartFiltersCompactModeContext, state: ChartFiltersCompactModeState): void => {
    state.retired = true;
    if (state.compactChangeDisposer) {
        state.compactChangeDisposer();
        state.compactChangeDisposer = null;
    }
    unbindCompactTrigger(state);
    if (context.elements.compactPanel) prepareEnterWithPresence(context.elements.compactPanel, false)();
    context.container.dataset['filtersPanelOpen'] = 'false';
    closeCompactPanel(context, state);
};

const toggleFullscreen = async (context: ChartFiltersFullscreenContext): Promise<void> => {
    const document = dom.getDocument();
    const fullscreenElement = context.fullscreenTarget ? (typeof context.fullscreenTarget === 'string' ? dom.resolve(context.fullscreenTarget, document) : context.fullscreenTarget) : context.container.closest('.history-chart-card, .hardware-insights-card, .chart-container, .card');

    if (!fullscreenElement) {
        return;
    }
    if (document.fullscreenElement) {
        await document.exitFullscreen();
        return;
    }
    await fullscreenElement.requestFullscreen();
};

const updateFullscreenIcon = (context: ChartFiltersFullscreenContext): void => {
    if (!context.button) {
        return;
    }
    const isFullscreen = Boolean(dom.getDocument().fullscreenElement);
    const icon = isFullscreen ? FILTER_ICON_NAMES.FULLSCREEN_EXIT : FILTER_ICON_NAMES.FULLSCREEN_ENTER;
    dom.setHTML(context.button, resolveIconMarkup(icon), { escape: false });
    context.button.setAttribute('aria-pressed', String(isFullscreen));
};

export type { ChartFiltersCompactModeContext, ChartFiltersCompactModeState, ChartFiltersFullscreenContext };
export { closeCompactPanel, createCompactModeState, disposeCompactMode, openCompactPanel, setupCompactMode, toggleCompactPanel, toggleFullscreen, updateCompactSummary, updateFullscreenIcon };
