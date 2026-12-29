/* SoAI - Shared routing base page layout actions [frontend/assets/ts/core/routing/pages/basepagelayout/actions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { observeUiViewport } from '@core/layout/uiViewportObservation.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { dom } from '@core/dom/dom.ts';
import { registerUnsavedChangesGuard } from '@core/navigationGuards.ts';
import { showUnsavedChangesConfirmation } from '@core/modals/unsavedChangesConfirmation.ts';
import { err } from '@core/routing/pages/basepagecore/actions.ts';
import { REMOTE_SEARCH_DEBOUNCE_MS } from '@core/search/searchDebounce.ts';
import type { BasePageLayoutState } from '@core/routing/pages/basepagelayout/state.ts';
import { isFunction, isNullOrUndefined, isString } from '@core/typeGuards.ts';
import { TabsComponent } from '@core/ui/controls/Tabs.ts';
import { renderSearchField } from '@core/ui/searchField.ts';
import type { TabsOptions } from '@core/ui/controls/tabs/types.ts';
import type { AttachViewportResizeOptions, CreateStandardSearchOptions, GridPosition, StandardSearchResult, UnsavedChangesGuardOptions } from '@core/routing/pages/pagetypes/public.ts';
import type { BasePageLayoutHost } from '@core/routing/pages/basepagelayout/contracts.ts';

const NOOP = (): void => {};

const initializeTabs = (page: BasePageLayoutHost, state: BasePageLayoutState, container: string | Element, options: TabsOptions = {}, onTabChange: (target: string, previousTarget: string | null) => void = () => undefined): TabsComponent | null => {
    const element = isString(container) ? page.getUI(container) : container;
    if (!(element instanceof HTMLElement)) {
        return null;
    }
    state.tabs?.destroy?.();
    state.tabs = new TabsComponent(element, {
        onTabChange,
        ...options
    });
    state.tabs.initialize();
    return state.tabs;
};

const getTabsComponent = (state: BasePageLayoutState): TabsComponent | null => state.tabs;

const registerUnsavedChangesProtection = (page: BasePageLayoutHost, _state: BasePageLayoutState, { hasUnsavedChanges, confirmMessage, guardId }: UnsavedChangesGuardOptions): (() => void) => {
    if (!isFunction(hasUnsavedChanges) || !isString(confirmMessage)) {
        throw new TypeError('Guard config invalid');
    }
    return registerUnsavedChangesGuard({
        owner: page.mountScope,
        id: guardId || `${page.pageId}-dirty-guard`,
        hasUnsavedChanges,
        getMessage: () => confirmMessage,
        shouldPromptOnNavigation: () => hasUnsavedChanges(),
        confirmNavigation: async () =>
            !hasUnsavedChanges()
                ? true
                : await showUnsavedChangesConfirmation({
                      owner: page.mountScope,
                      message: confirmMessage
                  }),
        addEventListener: (target: EventTarget, eventName: string, listener: EventListener, options?: AddEventListenerOptions) => page.on(target, eventName, listener, options)
    });
};

const updateGridPosition = (page: BasePageLayoutHost, _unusedValue: BasePageLayoutState, element: Element, position: GridPosition): void => {
    if (!element || !position) {
        throw new TypeError('Args invalid');
    }
    page.updateStyles(element, {
        gridColumn: `${position.x + 1} / span ${position.width}`,
        gridRow: `${position.y + 1} / span ${position.height}`
    });
};

const createStandardSearch = (page: BasePageLayoutHost, _state: BasePageLayoutState, selector: string | Element, options: CreateStandardSearchOptions): StandardSearchResult => {
    const { placeholder, onSearch = NOOP, onClear = NOOP, debounceTime = REMOTE_SEARCH_DEBOUNCE_MS, showIconOnMobile = false } = options;
    const container = isString(selector) ? page.getUI(selector) : selector;
    if (!container || dom.getData(container, 'searchInitialized')) {
        throw err('Search container invalid or initialized');
    }
    const containerId = container.id?.trim();
    if (!containerId) throw err('Search container requires a stable id');
    const inputId = `${containerId}-input`;
    if (!isString(placeholder) || !placeholder.trim()) {
        throw err('Search placeholder is required');
    }
    const searchActionClass = showIconOnMobile ? '' : 'u-hide-mobile-portrait';
    page.updateHTML(container, renderSearchField({ inputId, placeholder: placeholder.trim(), actionClassName: searchActionClass }), { escape: false });
    page.setDataAttribute(container, 'searchInitialized', 'true');
    page.flushDOMUpdates();
    const resolvedInput = dom.resolve('input.searchbar-input', container);
    if (!(resolvedInput instanceof HTMLInputElement)) {
        throw err('Search input missing');
    }
    const input = resolvedInput;
    const notify = debounceTime > 0 ? page.services.createDebouncedHandler((value: string) => onSearch(value), debounceTime) : (value: string): void => onSearch(value);
    page.on(input, 'input', (event: Event) => {
        if (!(event.target instanceof HTMLInputElement)) {
            return;
        }
        const value = event.target.value;
        notify(value);
        if (!value) {
            onClear();
        }
    });
    return { input, setValue: (value: string) => page.updateProperty(input, 'value', value) };
};

const attachViewportResize = (page: BasePageLayoutHost, section: Element, handler: () => void, { debounceMs, options }: AttachViewportResizeOptions = {}): (() => void) => {
    if (!(section instanceof HTMLElement)) throw err('Viewport resize requires a mounted page element');
    const scheduled = isNullOrUndefined(debounceMs) || debounceMs === 0 ? null : page.services.createDebouncedHandler(handler, debounceMs);
    const callback = scheduled ?? handler;
    let releaseViewport: (() => void) | null = null;
    const cleanup = (): void => {
        const failures: Error[] = [];
        options?.signal?.removeEventListener('abort', cleanup);
        runCleanupStepCollectingFailure(() => releaseViewport?.(), failures);
        releaseViewport = null;
        runCleanupStepCollectingFailure(() => scheduled?.cancel(), failures);
        throwCollectedCleanupFailures(failures);
    };
    try {
        releaseViewport = observeUiViewport(section, callback, options);
        options?.signal?.addEventListener('abort', cleanup, { once: true });
        if (options?.signal?.aborted) cleanup();
    } catch (error) {
        const failures = [ensureError(error)];
        runCleanupStepCollectingFailure(cleanup, failures);
        throwCollectedCleanupFailures(failures);
    }
    return cleanup;
};

export { attachViewportResize, createStandardSearch, getTabsComponent, initializeTabs, registerUnsavedChangesProtection, updateGridPosition };
