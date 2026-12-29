/* SoAI - Shared layout search manager events [frontend/assets/ts/core/layout/header/searchmanager/events.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { hasStudioRoute } from '@core/studio/presentation.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { dom } from '@core/dom/dom.ts';
import { getWindow } from '@core/environment/public.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { cancelFileExplorerContentPreviewRequest } from '@core/fileexplorerbrowser/contentPreview.ts';
import { isFunction } from '@core/typeGuards.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { runSearchSuggestions, SEARCH_SUGGESTION_RESULT_LIMIT } from '@core/search/searchSuggestions.ts';
import { removeSearchSuggestionCategoryState } from '@core/search/searchSuggestionPresentation.ts';
import { SEARCH_PANEL_SERVICE_ID } from '@core/search/protocols.ts';
import { SEARCH_MINIMUM_QUERY_LENGTH, normalizeSearchDisplayQuery } from '@core/search/searchQuery.ts';
import { isRouterInterface, isSearchPanelInterface } from '@core/layout/header/searchmanager/guards.ts';
import { buildSearchSearchingMarkup } from '@core/layout/header/searchmanager/actions.ts';
import { requireFloatingSearchDom, requireSearchDom } from '@core/layout/header/searchmanager/dom.ts';
import { createSearchFieldActions } from '@core/ui/searchField.ts';
import { isFloatingPresentation, syncFloatingSearchViewport } from '@core/layout/header/searchmanager/floatingPresentation.ts';
import { renderNavigationBackIcon } from '@core/layout/header/navigationBackButton.ts';
import type { HeaderSearchManagerContract, SearchPanelInterface } from '@core/layout/header/searchmanager/types.ts';

type SearchInitializationRuntime = Pick<HeaderSearchManagerContract, 'blurTimeoutId' | 'button' | 'cancelBlurTimer' | 'collapse' | 'container' | 'dropdown' | 'expand' | 'floatingGlyphAnimations' | 'floatingSession' | 'handleButtonClick' | 'handleInput' | 'handleKeyDown' | 'handleResize' | 'header' | 'input' | 'localize' | 'performSearch' | 'requireDom' | 'resetResults' | 'searchToken' | 'updateButtonIcon'>;
type SearchResizeRuntime = Pick<HeaderSearchManagerContract, 'collapse' | 'expanded' | 'floatingSession' | 'requireDom'>;
type SearchExecutionRuntime = Pick<HeaderSearchManagerContract, 'searchAbortController' | 'setSearchBusy' | 'displayNoResults' | 'displayResults' | 'displayResultsWithCategoryState' | 'displaySearchError' | 'displaySearchInitializing' | 'header' | 'isSessionActive' | 'panel' | 'requireDom' | 'requireDropdownItems' | 'searchToken' | 'showMessage' | 'startSearchRequest'>;
type SearchScheduleRuntime = SearchExecutionRuntime & Pick<HeaderSearchManagerContract, 'cancelScheduledSearch' | 'timeoutId'>;
type SearchInputRuntime = SearchScheduleRuntime & Pick<HeaderSearchManagerContract, 'cancelPendingSearch' | 'hideDropdown' | 'presentationOwner' | 'requireDom' | 'scheduleSearch'>;
type SearchKeyboardRuntime = Pick<HeaderSearchManagerContract, 'collapse' | 'floatingSession' | 'header' | 'navigateSearchItem' | 'requireDom' | 'requireDropdownItems' | 'selectedIndex'>;
type SearchButtonRuntime = Pick<HeaderSearchManagerContract, 'collapse' | 'expand' | 'expanded' | 'header' | 'requireDom'>;
type SearchSubmitRuntime = Pick<HeaderSearchManagerContract, 'header'>;

const submitSearchQuery = (manager: SearchSubmitRuntime, query: string): void => {
    manager.header.getStorage().addRecentSearch(query);
    manager.header.resolveService('core.router', isRouterInterface, 'Router').navigateWithQuery('search', { q: query });
};

const isFocusLeavingSearch = (container: HTMLElement, event: Event): boolean => event instanceof FocusEvent && event.relatedTarget instanceof Node && !container.contains(event.relatedTarget);

const initializeSearchManager = async (manager: SearchInitializationRuntime): Promise<void> => {
    const { container, input, button, dropdown } = requireSearchDom(manager.header);
    manager.container = container;
    manager.input = input;
    manager.button = button;
    manager.dropdown = dropdown;
    const { backdrop, back, bar } = requireFloatingSearchDom(manager.header);
    bar.replaceChildren(input, ...createSearchFieldActions(dom.getDocument(), 'header-search__action'));
    manager.header.updateHTML(back, renderNavigationBackIcon(), { escape: false });
    if (!isFunction(manager.header.closeDropdowns)) {
        throw new Error('Header must expose dropdown coordination support APIs');
    }
    manager.collapse({ blur: false });
    manager.localize();
    manager.header.on(manager.input, 'input', () => {
        manager.handleInput();
        manager.updateButtonIcon();
    });
    manager.header.on(manager.input, 'keydown', (event: Event) => {
        if (event instanceof KeyboardEvent) {
            manager.handleKeyDown(event);
        }
    });
    manager.header.on(manager.input, 'focus', () => {
        if (manager.floatingSession) {
            manager.cancelBlurTimer();
            return;
        }
        manager.expand();
        const { input } = manager.requireDom();
        const query = normalizeSearchDisplayQuery(input.value);
        if (query && query.length >= SEARCH_MINIMUM_QUERY_LENGTH) {
            manager.resetResults();
            const token = manager.searchToken;
            terminateHandledPromise(manager.performSearch(query, token));
        }
    });
    manager.header.on(manager.input, 'blur', (event: Event) => {
        if (manager.floatingSession && !isFocusLeavingSearch(container, event)) {
            return;
        }
        manager.blurTimeoutId = manager.header.setTimer(() => manager.collapse({ blur: false }), 200);
    });
    const dismiss = (event: Event): void => {
        event.preventDefault();
        event.stopPropagation();
        manager.collapse({});
    };
    manager.header.on(backdrop, 'click', dismiss);
    manager.header.on(back, 'click', dismiss);
    manager.header.on(container, 'keydown', (event: Event) => {
        if (!manager.floatingSession || !(event instanceof KeyboardEvent) || event.key !== 'Escape' || event.defaultPrevented) {
            return;
        }
        event.preventDefault();
        manager.collapse({});
        button.focus({ preventScroll: true });
    });
    const viewport = getWindow().visualViewport;
    if (viewport) {
        manager.header.on(viewport, 'resize', () => syncFloatingSearchViewport(manager));
        manager.header.on(viewport, 'scroll', () => syncFloatingSearchViewport(manager));
    }
    manager.header.on(manager.button, 'click', (event: Event) => manager.handleButtonClick(event));
    manager.header.on(getWindow(), 'resize', () => manager.handleResize());
    manager.header.on(getWindow(), INTERFACE_SCALE_CHANGED_EVENT, () => manager.handleResize());
};

const handleSearchResize = (manager: SearchResizeRuntime): void => {
    if (manager.expanded && manager.floatingSession !== isFloatingPresentation(manager.requireDom().container)) {
        manager.collapse({ blur: true });
    }
};

const ensureSearchPanel = async (manager: Pick<SearchExecutionRuntime, 'header' | 'panel'>): Promise<SearchPanelInterface> => {
    if (manager.panel) {
        if (!manager.panel.isInitialized) {
            await manager.panel.initialize();
        }
        return manager.panel;
    }
    const panel = manager.header.resolveService(SEARCH_PANEL_SERVICE_ID, isSearchPanelInterface, 'SearchPanel');
    if (!panel.isInitialized) {
        await panel.initialize();
    }
    manager.panel = panel;
    return panel;
};

const performSearch = async (manager: SearchExecutionRuntime, query: string, token: number = manager.searchToken): Promise<void> => {
    const normalizedQuery = normalizeSearchDisplayQuery(query);
    if (!normalizedQuery || normalizedQuery.length < SEARCH_MINIMUM_QUERY_LENGTH) {
        return;
    }
    if (!manager.isSessionActive(token)) {
        return;
    }
    const abortController = manager.startSearchRequest();
    manager.setSearchBusy(true);
    try {
        const searchPanel = await ensureSearchPanel(manager);
        if (!manager.isSessionActive(token) || abortController.signal.aborted) {
            return;
        }
        if (manager.requireDropdownItems().length === 0) manager.showMessage(buildSearchSearchingMarkup());
        if (!manager.isSessionActive(token) || abortController.signal.aborted) {
            return;
        }
        await runSearchSuggestions(
            normalizedQuery,
            { signal: abortController.signal, isCurrent: () => manager.isSessionActive(token) },
            {
                searchPrimary: (query, signal) => searchPanel.search(query, SEARCH_SUGGESTION_RESULT_LIMIT, { immediate: true, signal }),
                searchStudio: hasStudioRoute() ? (query, signal) => searchPanel.search(query, SEARCH_SUGGESTION_RESULT_LIMIT, { studioOnly: true, signal }) : undefined,
                searchFiles: (query, signal) => searchPanel.searchFiles(query, SEARCH_SUGGESTION_RESULT_LIMIT, { signal }),
                isSystemReady: () => searchPanel.isSystemReady?.() ?? true
            },
            {
                showResults: (items, state, extraState) => {
                    if (state) manager.displayResultsWithCategoryState(items, state, extraState);
                    else manager.displayResults(items);
                },
                showInitializing: () => manager.displaySearchInitializing(),
                showNoResults: (query) => manager.displayNoResults(query),
                removeCategoryState: (category) => {
                    removeSearchSuggestionCategoryState(manager.requireDom().dropdown, category);
                },
                reportFileSearchFailure: (error) => {
                    errorHandler.warn('HeaderSearch', 'File search execution failed', error);
                    manager.header.logger('warn', 'File search execution failed', error);
                }
            }
        );
    } catch (error) {
        const runtimeError = ensureError(error);
        if (isAbortError(runtimeError) || !manager.isSessionActive(token) || abortController.signal.aborted) {
            return;
        }
        manager.header.logger('warn', 'Search execution failed', runtimeError);
        manager.displaySearchError(runtimeError);
    } finally {
        if (manager.isSessionActive(token) && manager.searchAbortController === abortController) {
            manager.setSearchBusy(false);
        }
    }
};

const scheduleSearch = (manager: SearchScheduleRuntime, query: string, token: number = manager.searchToken): void => {
    manager.cancelScheduledSearch();
    manager.timeoutId = manager.header.setTimer(() => {
        terminateHandledPromise(performSearch(manager, query, token));
    }, 300);
};

const handleInput = (manager: SearchInputRuntime): void => {
    cancelFileExplorerContentPreviewRequest(manager.presentationOwner);
    const query = normalizeSearchDisplayQuery(manager.requireDom().input.value);
    if (!query || query.length < SEARCH_MINIMUM_QUERY_LENGTH) {
        manager.hideDropdown();
        return;
    }
    manager.cancelPendingSearch();
    manager.setSearchBusy(true);
    manager.scheduleSearch(query, manager.searchToken);
};

const handleKeyDown = (manager: SearchKeyboardRuntime, event: KeyboardEvent): void => {
    const items = manager.requireDropdownItems();
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        manager.navigateSearchItem(items, event.key === 'ArrowDown' ? 1 : -1);
        return;
    }
    if (event.key === 'Enter') {
        event.preventDefault();
        if (manager.selectedIndex >= 0 && items[manager.selectedIndex]) {
            const selected = items[manager.selectedIndex];
            if (selected) {
                selected.click();
            }
            return;
        }
        const query = normalizeSearchDisplayQuery(manager.requireDom().input.value);
        if (query) {
            submitSearchQuery(manager, query);
            manager.collapse({});
        }
        return;
    }
    if (event.key === 'Escape') {
        event.preventDefault();
        const { button } = manager.requireDom();
        const floating = manager.floatingSession;
        manager.collapse({});
        if (floating) {
            button.focus({ preventScroll: true });
        }
    }
};

const handleButtonClick = (manager: SearchButtonRuntime, event: Event): void => {
    event.preventDefault();
    if (manager.expanded) {
        const { input } = manager.requireDom();
        const query = normalizeSearchDisplayQuery(input.value);
        if (query) {
            submitSearchQuery(manager, query);
        }
        manager.collapse({});
        return;
    }
    manager.expand();
};

export { ensureSearchPanel, handleButtonClick, handleInput, handleKeyDown, handleSearchResize, initializeSearchManager, performSearch, scheduleSearch };
