/* SoAI - Search landing interactions and suggestion lifetime [frontend/assets/ts/pages/search/controllers/landingController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { WebuiPermissionsUnavailableError } from '@core/access/permissionFailure.ts';
import { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { getMatchMedia } from '@core/environment/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { resolveHandledOperationCause } from '@core/operationErrorNotifier.ts';
import { i18n } from '@core/i18n/index.ts';
import type { ResourceTracker } from '@core/resourcetracker/service.ts';
import type { PageDom } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { PageLayout } from '@core/routing/pages/basepagelayout/PageLayout.ts';
import { resolveSearchCategoryTab } from '@core/search/searchCategory.ts';
import { normalizeSearchDisplayQuery, SEARCH_MINIMUM_QUERY_LENGTH } from '@core/search/searchQuery.ts';
import { runSearchSuggestions } from '@core/search/searchSuggestions.ts';
import { hasStudioRoute } from '@core/studio/presentation.ts';
import { resolveSearchSuggestionControlKey, applySearchSuggestionSelection, moveSearchSuggestionSelection, removeSearchSuggestionCategoryState, renderSearchSuggestionMessage, replaceSearchSuggestionContent } from '@core/search/searchSuggestionPresentation.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML } from '@core/security/uiHtml.ts';
import { applyLogoBranding } from '@core/ui/branding/pageBranding.ts';
import { bindReloadFailure, renderReloadFailure } from '@core/ui/reloadFailure.ts';
import { setSearchFieldLoading } from '@core/ui/searchField.ts';
import { SEARCH_ACTION_CLEAR_RECENT, SEARCH_ACTION_OPEN_CATEGORY, SEARCH_ACTION_OPEN_ITEM, SEARCH_ACTION_SELECT_RECENT, SEARCH_ACTION_SUBMIT_QUERY, type SearchActionId } from '@pages/search/actions.ts';
import { requireSearchLandingFieldControl, canFocusSearchLanding, collectLandingControls, collectLandingItems, requireLandingRecovery, requireSearchLandingUi } from '@pages/search/dom.ts';
import { removeWithPresence } from '@core/animations/presence/public.ts';
import { bindSearchLandingFocus, bindSearchLandingViewport } from '@pages/search/controllers/landingSession.ts';
import type { SearchLandingUiRefs } from '@pages/search/types.ts';
import type { SearchDataController } from '@pages/search/controllers/dataController.ts';
import type { SearchRenderController } from '@pages/search/controllers/renderController.ts';
import type { SearchHistoryDependencies } from '@pages/search/services/contracts.ts';

interface SearchLandingDependencies {
    pageDom: PageDom;
    resources: Pick<ResourceTracker, 'requestAnimationFrame'>;
    layout: Pick<PageLayout, 'createSearch'>;
    data: Pick<SearchDataController, 'executeSuggestionSearch' | 'executeSuggestionFileSearch' | 'isSearchReady'>;
    renderer: Pick<SearchRenderController, 'renderRecentSearchesMarkup' | 'renderSuggestionsMarkup' | 'renderSuggestionMessage'>;
    history: SearchHistoryDependencies;
    navigate(query: Record<string, string>): void;
    cancelFilePreview(): void;
    activate(element: HTMLElement): void;
    reportError(error: Error): void;
}

export class SearchLandingController {
    readonly #dependencies: SearchLandingDependencies;
    readonly #suggestionsScope = new LifecycleScope();
    #refs: SearchLandingUiRefs | null = null;
    #input: HTMLInputElement | null = null;
    #fieldControl: HTMLElement | null = null;
    #refreshViewport: (() => void) | null = null;
    #acceptSuggestions = false;
    #composing = false;
    #pendingQuery = '';
    #renderedQuery = '';
    #completedQuery = '';
    #selectedIndex = -1;
    #unbindRecovery: (() => void) | null = null;

    constructor(dependencies: SearchLandingDependencies) {
        this.#dependencies = dependencies;
    }

    initialize(): void {
        const refs = requireSearchLandingUi({ pageDom: this.#dependencies.pageDom });
        this.#refs = refs;
        applyLogoBranding(this.#dependencies.pageDom, refs.logo, this.#dependencies.resources);
        const field = this.#dependencies.layout.createSearch(refs.field, {
            placeholder: i18n.t('search.searchPlaceholder'),
            showIconOnMobile: true,
            onSearch: this.#onSearch
        });
        this.#input = field.input;
        this.#fieldControl = requireSearchLandingFieldControl({ pageDom: this.#dependencies.pageDom });
        field.input.setAttribute('aria-label', i18n.t('search.searchPlaceholder'));
        field.input.setAttribute('aria-controls', refs.panel.id);
        field.input.setAttribute('enterkeyhint', 'search');
        field.input.setAttribute('autocomplete', 'off');
        this.#renderRecent();
    }

    bindEvents(signal: AbortSignal): void {
        const refs = this.#refs;
        const input = this.#input;
        if (!refs || !input || signal.aborted) return;
        this.#refreshViewport = bindSearchLandingViewport(refs, signal);
        input.addEventListener(
            'input',
            () => {
                this.#dependencies.cancelFilePreview();
                this.#suggestionsScope.abort('search-suggestions-invalidated');
                this.#pendingQuery = '';
                this.#completedQuery = '';
                this.#resetSelection();
                refs.panel.inert = true;
                this.#acceptSuggestions = !this.#composing && this.#query().length >= SEARCH_MINIMUM_QUERY_LENGTH;
                if (!this.#acceptSuggestions) this.closePanel();
                else this.#setBusy(true);
            },
            { signal }
        );
        input.addEventListener(
            'compositionstart',
            () => {
                this.#composing = true;
                this.closePanel();
            },
            { signal }
        );
        input.addEventListener(
            'compositionend',
            () => {
                this.#composing = false;
                this.#acceptSuggestions = true;
            },
            { signal }
        );
        bindSearchLandingFocus(refs, input, signal, {
            onFocus: this.#openSuggestions,
            onDismiss: () => this.closePanel()
        });
        input.addEventListener('click', this.#openSuggestions, { signal });
        input.addEventListener(
            'keydown',
            (event) => {
                if (event.isComposing || this.#composing) return;
                if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                    if (this.#query().length < SEARCH_MINIMUM_QUERY_LENGTH) return;
                    event.preventDefault();
                    if (refs.panel.classList.contains('u-hidden')) this.#openSuggestions();
                    const items = this.#currentItems();
                    this.#selectItem(items, moveSearchSuggestionSelection(items, this.#selectedIndex, event.key === 'ArrowDown' ? 1 : -1));
                } else if (event.key === 'Enter') {
                    event.preventDefault();
                    const selected = this.#currentItems()[this.#selectedIndex];
                    if (selected) selected.click();
                    else this.#submit();
                }
            },
            { signal }
        );
        refs.panel.addEventListener(
            'mousedown',
            (event) => {
                if (event.button === 0) event.preventDefault();
            },
            { signal }
        );
        input.ownerDocument.addEventListener(
            'pointerdown',
            (event) => {
                if (event.target instanceof Node && !refs.combobox.contains(event.target)) this.closePanel();
            },
            { signal, capture: true }
        );
        signal.addEventListener('abort', () => this.closePanel(), { once: true });
    }

    handleAction(action: SearchActionId, element: HTMLElement): void {
        if (action === SEARCH_ACTION_CLEAR_RECENT) {
            this.#dependencies.history.clearRecentSearches();
            const category = this.#refs?.recent.firstElementChild;
            if (category instanceof HTMLElement) removeWithPresence(category);
            return;
        }
        if (action === SEARCH_ACTION_SELECT_RECENT) {
            const query = normalizeSearchDisplayQuery(element.dataset['search'] ?? '');
            if (!query) throw new Error('Recent search requires a query');
            this.closePanel();
            this.#dependencies.navigate({ q: query });
            return;
        }
        if (!this.#acceptSuggestions || this.#renderedQuery !== this.#query()) return;
        if (action === SEARCH_ACTION_SUBMIT_QUERY) this.#submit();
        else if (action === SEARCH_ACTION_OPEN_CATEGORY) {
            const query = this.#query();
            const category = element.dataset['searchCategory'];
            if (!category) throw new Error('Search category action requires a category');
            this.closePanel();
            this.#dependencies.navigate({ q: query, tab: resolveSearchCategoryTab(category) });
        } else if (action === SEARCH_ACTION_OPEN_ITEM) {
            this.closePanel();
            this.#dependencies.activate(element);
        }
    }

    focus(): void {
        if (getMatchMedia()('(pointer: fine)').matches && this.#input?.isConnected && this.#refs && canFocusSearchLanding(this.#refs.root, this.#input)) this.#input.focus({ preventScroll: true });
    }

    closePanel(): void {
        this.#acceptSuggestions = false;
        this.#suggestionsScope.abort('search-suggestions-invalidated');
        this.#pendingQuery = '';
        this.#resetSelection();
        if (this.#refs) {
            this.#refs.panel.classList.add('u-hidden');
            this.#refs.panel.inert = true;
            this.#setBusy(false);
        }
    }

    destroy(): void {
        if (this.#refs) this.#dependencies.cancelFilePreview();
        this.closePanel();
        this.#unbindRecovery?.();
        this.#unbindRecovery = null;
        this.#refs = null;
        this.#input = null;
        this.#fieldControl = null;
        this.#refreshViewport = null;
    }

    #resetSelection(): void {
        this.#selectItem(this.#refs ? collectLandingItems(this.#refs.panel) : [], -1, false);
    }

    #selectItem(items: readonly HTMLElement[], index: number, scroll = true): void {
        this.#selectedIndex = index;
        applySearchSuggestionSelection(items, index, { scroll });
        if (this.#refs) this.#refs.status.textContent = items[index]?.getAttribute('aria-label') ?? '';
    }

    #setBusy(busy: boolean): void {
        if (this.#fieldControl) setSearchFieldLoading(this.#fieldControl, busy);
    }

    #query(): string {
        return normalizeSearchDisplayQuery(this.#input?.value ?? '');
    }

    #currentItems(): HTMLElement[] {
        return this.#refs && this.#acceptSuggestions && this.#renderedQuery === this.#query() && !this.#refs.panel.classList.contains('u-hidden') ? collectLandingItems(this.#refs.panel) : [];
    }

    readonly #openSuggestions = (): void => {
        const refs = this.#refs;
        const query = this.#query();
        if (!refs || this.#composing || query.length < SEARCH_MINIMUM_QUERY_LENGTH || !refs.panel.classList.contains('u-hidden')) return;
        this.#acceptSuggestions = true;
        if (this.#completedQuery === query) {
            this.#refreshViewport?.();
            this.#dependencies.pageDom.flush();
            refs.panel.inert = false;
            refs.panel.classList.remove('u-hidden');
        } else this.#onSearch(query);
    };

    #submit(): void {
        const query = this.#query();
        if (!query) return;
        this.closePanel();
        this.#dependencies.navigate({ q: query });
    }

    #renderRecent(): void {
        if (!this.#refs) return;
        const recent = this.#dependencies.history.getRecentSearches();
        this.#dependencies.pageDom.updateHtml(this.#refs.recent, recent.length ? this.#dependencies.renderer.renderRecentSearchesMarkup(recent, 'landing') : EMPTY_UI_HTML);
    }

    #render(markup: TrustedHtml, query: string): void {
        const refs = this.#refs;
        if (!refs) return;
        this.#unbindRecovery?.();
        this.#unbindRecovery = null;
        this.#refreshViewport?.();
        const focused = refs.panel.contains(refs.panel.ownerDocument.activeElement) ? refs.panel.ownerDocument.activeElement : null;
        const focusedKey = focused instanceof HTMLElement ? resolveSearchSuggestionControlKey(focused) : null;
        const selected = query === this.#renderedQuery ? this.#currentItems()[this.#selectedIndex] : undefined;
        const selectedKey = selected ? resolveSearchSuggestionControlKey(selected) : null;
        replaceSearchSuggestionContent(refs.panel, markup, (element, html) => {
            this.#dependencies.pageDom.updateHtml(element, html);
            this.#dependencies.pageDom.flush();
        });
        refs.panel.inert = false;
        if (focusedKey !== null) {
            const replacement = collectLandingControls(refs.panel).find((element) => resolveSearchSuggestionControlKey(element) === focusedKey);
            (replacement ?? this.#input)?.focus({ preventScroll: true });
        }
        this.#renderedQuery = query;
        const items = this.#currentItems();
        this.#selectItem(items, selectedKey === null ? -1 : items.findIndex((item) => resolveSearchSuggestionControlKey(item) === selectedKey), false);
    }

    readonly #onSearch = (query: string): void => {
        this.#search(query).catch((error) => this.#dependencies.reportError(ensureError(error)));
    };

    async #search(value: string): Promise<void> {
        const query = normalizeSearchDisplayQuery(value);
        if (!this.#refs || !this.#acceptSuggestions || this.#composing || query !== this.#query() || query.length < SEARCH_MINIMUM_QUERY_LENGTH || this.#pendingQuery === query || this.#completedQuery === query) return;
        const refs = this.#refs;
        this.#pendingQuery = query;
        const request = this.#suggestionsScope.begin('search-suggestions-superseded');
        const isRequestCurrent = (): boolean => this.#suggestionsScope.isCurrent(request);
        const isCurrent = (): boolean => isRequestCurrent() && this.#acceptSuggestions && query === this.#query();
        this.#setBusy(true);
        try {
            if (!refs.panel.childElementCount) this.#render(renderSearchSuggestionMessage('searching', i18n.t('search.status.searching')), query);
            await runSearchSuggestions(
                query,
                { signal: request.signal, isCurrent },
                {
                    searchPrimary: (term, signal) => this.#dependencies.data.executeSuggestionSearch(term, { signal }),
                    searchStudio: hasStudioRoute() ? (term, signal) => this.#dependencies.data.executeSuggestionSearch(term, { studioOnly: true, signal }) : undefined,
                    searchFiles: (term, signal) => this.#dependencies.data.executeSuggestionFileSearch(term, signal),
                    isSystemReady: () => this.#dependencies.data.isSearchReady()
                },
                {
                    showResults: (items, state, extraState) => this.#render(this.#dependencies.renderer.renderSuggestionsMarkup(items, state, query, extraState), query),
                    showInitializing: () => this.#render(this.#dependencies.renderer.renderSuggestionMessage('preparing', i18n.t('search.status.preparing'), query), query),
                    showNoResults: () => this.#render(this.#dependencies.renderer.renderSuggestionMessage('noResults', i18n.t('search.noResults.notFound', { query }), query), query),
                    removeCategoryState: (category) => {
                        if (removeSearchSuggestionCategoryState(refs.panel, category)) this.#input?.focus({ preventScroll: true });
                    },
                    reportFileSearchFailure: (error) => errorHandler.warn('SearchLanding', 'File search failed', error)
                }
            );
            if (isCurrent()) this.#completedQuery = query;
        } catch (error) {
            const failure = ensureError(error);
            if (!isCurrent() || isAbortError(failure)) return;
            if (failure instanceof WebuiPermissionsUnavailableError) {
                this.#render(renderReloadFailure(i18n.t('search.errors.searchFailed')), query);
                this.#unbindRecovery = bindReloadFailure(requireLandingRecovery(refs.panel));
            } else {
                this.#render(renderSearchSuggestionMessage('error', resolveHandledOperationCause(failure) ?? i18n.t('search.errors.genericError')), query);
                errorHandler.warn('SearchLanding', 'Suggestion search failed', failure);
            }
        } finally {
            if (isRequestCurrent()) {
                this.#pendingQuery = '';
                this.#setBusy(false);
            }
        }
    }
}
