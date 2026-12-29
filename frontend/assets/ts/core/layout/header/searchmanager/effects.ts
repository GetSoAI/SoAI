/* SoAI - Shared layout search manager effects [frontend/assets/ts/core/layout/header/searchmanager/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setBackDismissal } from '@core/backDismissal.ts';
import { WebuiPermissionsUnavailableError } from '@core/access/permissionFailure.ts';
import { replaceSearchSuggestionContent, applySearchSuggestionSelection, moveSearchSuggestionSelection } from '@core/search/searchSuggestionPresentation.ts';
import { renderReloadFailure, bindReloadFailure } from '@core/ui/reloadFailure.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { dom } from '@core/dom/dom.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { cancelFileExplorerContentPreviewRequest, isFileExplorerContentPreviewApi, openFileExplorerContentPreview } from '@core/fileexplorerbrowser/contentPreview.ts';
import { i18n } from '@core/i18n/index.ts';
import { setHeaderDropdownState } from '@core/layout/header/dropdownController.ts';
import { normalizeSearchCategory } from '@core/search/searchCategory.ts';
import { readSearchResultDataset, resolveSearchResultNavigation } from '@core/search/searchResultActivation.ts';
import { normalizeSearchDisplayQuery } from '@core/search/searchQuery.ts';
import type { SearchItem } from '@core/search/searchTypes.ts';
import { EMPTY_UI_HTML } from '@core/security/uiHtml.ts';
import { buildSearchErrorMarkup, buildSearchInitializingMarkup, buildSearchNoResultsMarkup, buildSearchResultsMarkup, getSearchButtonRenderState } from '@core/layout/header/searchmanager/actions.ts';
import { enterFloatingSearch, exitFloatingSearch, isFloatingPresentation, isFloatingSearchExiting, settleFloatingExit } from '@core/layout/header/searchmanager/floatingPresentation.ts';
import { isRouterInterface } from '@core/layout/header/searchmanager/guards.ts';
import { requireFloatingSearchDom } from '@core/layout/header/searchmanager/dom.ts';
import type { HeaderSearchManagerContract, SearchManagerCollapseOptions, RouterInterface, SearchManagerRefs, SearchNavigationCommand } from '@core/layout/header/searchmanager/types.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import type { SearchCategoryStateMarkupOptions } from '@core/search/searchCategoryStateMarkup.ts';

type SearchEffectsRuntime = Pick<HeaderSearchManagerContract, 'presentationOwner' | 'abortSearchRequest' | 'advanceSearchToken' | 'button' | 'cancelBlurTimer' | 'cancelScheduledSearch' | 'collapse' | 'container' | 'displaySearchError' | 'dropdown' | 'expanded' | 'floatingGlyphAnimations' | 'floatingSession' | 'header' | 'input' | 'panel' | 'requireDom' | 'requireDropdownItems' | 'selectedIndex' | 'setSearchBusy' | 'statusManager' | 'updateSelectedItems'>;
type SearchMessageRuntime = Pick<SearchEffectsRuntime, 'requireDom' | 'header' | 'selectedIndex'>;

const getSearchManagerRefs = (manager: SearchEffectsRuntime): SearchManagerRefs | null => {
    const container = manager.container;
    const input = manager.input;
    const button = manager.button;
    const dropdown = manager.dropdown;
    if (!(container instanceof HTMLElement) || !(input instanceof HTMLInputElement) || !(button instanceof HTMLElement) || !(dropdown instanceof HTMLElement)) {
        return null;
    }
    return { container, input, button, dropdown };
};

const renderSearchButtonFromRefs = (manager: SearchEffectsRuntime, refs: Pick<SearchManagerRefs, 'button' | 'input'>): void => {
    const hasText = Boolean(normalizeSearchDisplayQuery(refs.input?.value ?? ''));
    const state = getSearchButtonRenderState(manager.expanded, hasText, (name, options) => manager.header.icons.get(name, options));
    const hasSearchIconLayer = dom.resolve('.header-search__button-icon--search', refs.button) instanceof HTMLElement;
    const hasCloseIconLayer = dom.resolve('.header-search__button-icon--close', refs.button) instanceof HTMLElement;
    const hasIconLayers = hasSearchIconLayer && hasCloseIconLayer;
    if (!hasIconLayers) {
        manager.header.updateHTML(refs.button, state.iconMarkup, { escape: false });
    }
    manager.header.updateAttribute(refs.button, 'data-search-button-state', state.iconType);
    setTooltipText(refs.button, state.ariaLabel);
    manager.header.updateAttribute(refs.button, 'aria-label', state.ariaLabel);
    manager.header.updateAttribute(refs.button, 'aria-expanded', manager.expanded ? 'true' : 'false');
    manager.header.updateAttribute(refs.button, 'aria-haspopup', 'true');
};

const resolveSearchRouter = (manager: SearchEffectsRuntime): RouterInterface => {
    return manager.header.resolveService('core.router', isRouterInterface, 'Router');
};

const renderSearchButton = (manager: SearchEffectsRuntime): void => {
    const { button, input } = manager.requireDom();
    renderSearchButtonFromRefs(manager, { button, input });
};

const updateSearchSelectedItems = (manager: SearchEffectsRuntime, nodes: HTMLElement[], options: { scroll?: boolean } = {}): void => {
    applySearchSuggestionSelection(nodes, manager.selectedIndex, options);
};

const navigateSearchItem = (manager: SearchEffectsRuntime, nodes: HTMLElement[], delta: number): void => {
    if (!nodes.length) {
        return;
    }
    manager.selectedIndex = moveSearchSuggestionSelection(nodes, manager.selectedIndex, delta);
    manager.updateSelectedItems(nodes);
};

const handleSearchItemNavigation = async (manager: SearchEffectsRuntime, node: HTMLElement): Promise<void> => {
    try {
        const router = resolveSearchRouter(manager);
        const dataset = node?.dataset ?? {};
        const searchDataset = readSearchResultDataset(dataset);
        const navigation: SearchNavigationCommand = resolveSearchResultNavigation(searchDataset);
        manager.collapse({ blur: false });
        const normalizedType = normalizeSearchCategory(searchDataset.type ?? '');
        const shouldOpenFilePreview = normalizedType === 'files' && searchDataset.fileEntryType === 'file' && Boolean(searchDataset.filePath);
        const shouldOpenPromptPreview = normalizedType === 'prompt' && Boolean(searchDataset.id);
        if (shouldOpenFilePreview && searchDataset.filePath) {
            const api = manager.header.resolveService('core.apiClient', isFileExplorerContentPreviewApi, 'API client');
            const opened = await openFileExplorerContentPreview(api, searchDataset.filePath, manager.presentationOwner);
            if (opened) {
                return;
            }
        } else if (shouldOpenPromptPreview && searchDataset.id) {
            cancelFileExplorerContentPreviewRequest(manager.presentationOwner);
            const panel = manager.panel;
            if (!panel) {
                throw new Error('Search panel is unavailable for prompt preview');
            }
            const opened = await panel.openPromptPreview(searchDataset.id);
            if (opened) {
                return;
            }
        } else {
            cancelFileExplorerContentPreviewRequest(manager.presentationOwner);
        }
        if (navigation.query) {
            router.navigateWithQuery(navigation.route, navigation.query, { force: navigation.route === 'fileExplorer' });
            return;
        }
        await router.navigate(navigation.route);
    } catch (error) {
        const runtimeError = ensureError(error);
        manager.header.logger('error', 'Search result activation failed', runtimeError);
        manager.displaySearchError();
    }
};

const replaceSearchDropdownContent = (manager: SearchMessageRuntime, markup: TrustedHtml): void => {
    replaceSearchSuggestionContent(manager.requireDom().dropdown, markup, (element, html) => manager.header.updateHTML(element, html, { escape: false }));
    manager.selectedIndex = -1;
};

const showSearchMessage = (manager: SearchMessageRuntime, markup: TrustedHtml): boolean => {
    const { button } = manager.requireDom();
    const styles = getComputedStyle(button);
    if (styles.display === 'none' || button.classList.contains('u-hidden')) {
        return false;
    }
    replaceSearchDropdownContent(manager, markup);
    return true;
};

const wireSearchResultItems = (manager: SearchEffectsRuntime): void => {
    const items = manager.requireDropdownItems();
    items.forEach((item, index) => {
        manager.header.on(item, 'mousedown', () => {
            manager.cancelBlurTimer();
        });
        manager.header.on(item, 'click', (event: Event) => {
            event.preventDefault();
            terminateHandledPromise(handleSearchItemNavigation(manager, item));
        });
        manager.header.on(item, 'mouseenter', () => {
            manager.selectedIndex = index;
            manager.updateSelectedItems(items, { scroll: false });
        });
        manager.header.on(item, 'mouseleave', () => {
            manager.selectedIndex = -1;
            manager.updateSelectedItems(items, { scroll: false });
        });
    });
};

const renderSearchMarkup = (manager: SearchEffectsRuntime, markup: TrustedHtml): void => {
    replaceSearchDropdownContent(manager, markup);
    wireSearchResultItems(manager);
};

const renderSearchResults = (manager: SearchEffectsRuntime, results: SearchItem[]): void => {
    const markup = buildSearchResultsMarkup(results, manager.statusManager, (name, options) => manager.header.icons.get(name, options));
    renderSearchMarkup(manager, markup);
};

const renderSearchResultsWithCategoryState = (manager: SearchEffectsRuntime, results: SearchItem[], state: SearchCategoryStateMarkupOptions, extraState?: SearchCategoryStateMarkupOptions): void => {
    const markup = buildSearchResultsMarkup(results, manager.statusManager, (name, options) => manager.header.icons.get(name, options), state, extraState);
    renderSearchMarkup(manager, markup);
};

const renderSearchNoResults = (manager: SearchEffectsRuntime, query: string): void => {
    const markup = buildSearchNoResultsMarkup(query);
    showSearchMessage(manager, markup);
};

const renderSearchInitializing = (manager: SearchEffectsRuntime): void => {
    const message = buildSearchInitializingMarkup();
    showSearchMessage(manager, message);
};

const renderSearchError = (manager: SearchMessageRuntime, error?: Error): void => {
    const permissionFailure = error instanceof WebuiPermissionsUnavailableError;
    const message = permissionFailure ? renderReloadFailure(i18n.t('header.search.failed')) : buildSearchErrorMarkup();
    const rendered = showSearchMessage(manager, message);
    if (permissionFailure && rendered) {
        const root = manager.requireDom().dropdown;
        const failure = dom.resolve('.reload-failure', root);
        if (!(failure instanceof HTMLElement)) throw new Error('Search permission failure requires recovery controls');
        bindReloadFailure(failure);
    }
};

const resetSearchDropdown = (manager: SearchEffectsRuntime): void => {
    const { dropdown } = manager.requireDom();
    manager.header.updateHTML(dropdown, EMPTY_UI_HTML, { escape: false });
    manager.header.addClassName(dropdown, 'u-hidden');
    manager.selectedIndex = -1;
};

const collapseSearchManager = (manager: SearchEffectsRuntime, options: SearchManagerCollapseOptions = {}): void => {
    if (manager.container) setBackDismissal(manager.container, null);
    manager.cancelScheduledSearch();
    manager.cancelBlurTimer();
    manager.abortSearchRequest();
    manager.advanceSearchToken();
    const refs = getSearchManagerRefs(manager);
    const { blur = true } = options;
    if (!refs) {
        if (manager.input instanceof HTMLInputElement) {
            manager.header.updateProperty(manager.input, 'value', '');
        }
        manager.selectedIndex = -1;
        manager.expanded = false;
        setHeaderDropdownState(manager.button, false);
        return;
    }
    const { container, input, button, dropdown } = refs;
    manager.selectedIndex = -1;
    manager.setSearchBusy(false);
    if (manager.floatingSession) {
        input.blur();
        exitFloatingSearch(manager);
    } else if (isFloatingSearchExiting(manager)) {
        return;
    } else {
        manager.header.updateHTML(dropdown, EMPTY_UI_HTML, { escape: false });
        manager.header.addClassName(dropdown, 'u-hidden');
        manager.header.updateProperty(input, 'value', '');
        manager.header.removeClassName(container, 'header-search--expanded');
        if (blur) {
            manager.input?.blur();
        }
        manager.header.updateProperty(input, 'disabled', true);
    }
    manager.expanded = false;
    renderSearchButtonFromRefs(manager, { button, input });
    setHeaderDropdownState(button, false);
};

const localizeSearchManager = (manager: SearchEffectsRuntime): void => {
    const { container, input } = manager.requireDom();
    const { back, bar } = requireFloatingSearchDom(manager.header);
    const label = i18n.t('header.search.placeholder');
    manager.header.updateAttribute(input, 'placeholder', label);
    manager.header.updateAttribute(input, 'aria-label', label);
    const backLabel = i18n.t('common.back');
    setTooltipText(back, backLabel);
    manager.header.updateAttribute(back, 'aria-label', backLabel);
    const clear = dom.resolve('.searchbar-clear', bar);
    if (!(clear instanceof HTMLElement)) throw new Error('Header search requires its clear action');
    const clearLabel = i18n.t('common.search.clear');
    setTooltipText(clear, clearLabel);
    manager.header.updateAttribute(clear, 'aria-label', clearLabel);
    renderSearchButton(manager);
    manager.header.updateAttribute(container, 'aria-label', i18n.t('header.search.containerAria'));
};

const expandSearchManager = (manager: SearchEffectsRuntime): void => {
    const { container, input } = manager.requireDom();
    manager.cancelBlurTimer();
    manager.header.closeDropdowns({ except: 'search' });
    if (!manager.floatingSession) {
        if (isFloatingPresentation(container)) {
            enterFloatingSearch(manager);
        } else {
            settleFloatingExit(manager);
        }
    }
    manager.header.addClassName(container, 'header-search--expanded');
    manager.header.updateProperty(input, 'disabled', false);
    input.focus({ preventScroll: true });
    manager.expanded = true;
    setBackDismissal(container, () => manager.collapse({}));
    renderSearchButton(manager);
    setHeaderDropdownState(manager.button, true);
};

const onSearchNavigation = (manager: SearchEffectsRuntime, component: string | null): void => {
    const { button } = manager.requireDom();
    if (manager.floatingSession) {
        collapseSearchManager(manager, {});
    }
    if (component === 'search') {
        manager.header.addClassName(button, 'u-hidden');
        collapseSearchManager(manager, { blur: false });
        return;
    }
    manager.header.removeClassName(button, 'u-hidden');
};

export { collapseSearchManager, expandSearchManager, handleSearchItemNavigation, localizeSearchManager, navigateSearchItem, onSearchNavigation, renderSearchButton, renderSearchError, renderSearchInitializing, renderSearchNoResults, renderSearchResults, renderSearchResultsWithCategoryState, resetSearchDropdown, showSearchMessage, updateSearchSelectedItems };
