/* SoAI - Studio history paging, search and live membership [frontend/assets/ts/pages/studio/controllers/HistoryController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import type { StudioHistoryPage } from '@core/api/contracts/studioContracts.ts';
import { readApiErrorDetail } from '@core/api/errorPayloads.ts';
import { LatestRequestController } from '@core/concurrency/latestRequest.ts';
import { debounce } from '@core/primitives/timing.ts';
import { REMOTE_SEARCH_DEBOUNCE_MS } from '@core/search/searchDebounce.ts';
import { normalizeSearchDisplayQuery } from '@core/search/searchQuery.ts';
import { isAbortError, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { setSearchFieldLoading } from '@core/ui/searchField.ts';
import { COLLECTION_DISPLAY_MODE_ICONS, COLLECTION_DISPLAY_MODES, getCollectionDisplayModeLabels, ViewModeController } from '@core/uiprimitives/viewmode/public.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioHistoryFilters, StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { HistoryListController } from '@pages/studio/controllers/HistoryListController.ts';
import type { JobsController } from '@pages/studio/controllers/JobsController.ts';
import { isHistoryFilterField } from '@pages/studio/mappers/historyPresentationDomain.ts';
import { requireStudioChild } from '@pages/studio/dom.ts';
import { replaceChildrenFromTrustedHtml } from '@core/dom/html.ts';
import { syncHistoryCount } from '@pages/studio/rendering/historyRowWidget.ts';
import { renderHistoryFilters, renderHistoryTools } from '@pages/studio/rendering/historyWidget.ts';

const PAGE_SIZE = 20;
const HISTORY_LAYOUT_STORAGE_KEY = 'soai.studio.historyViewMode';

interface HistoryHooks {
    readonly jobs: JobsController;
}

interface HistoryRead {
    readonly page: StudioHistoryPage;
    readonly revision: number;
    readonly query: string;
    readonly filters: StudioHistoryFilters;
    readonly reset: boolean;
}

class HistoryController {
    readonly #host: StudioPageHost;
    readonly #hooks: HistoryHooks;
    readonly list: HistoryListController;
    #layout: ViewModeController | null = null;
    readonly #revision = new SequenceToken();
    #committedRevision: number | null = null;

    get #invalidated(): boolean {
        return this.#committedRevision !== this.#revision.value;
    }
    #revealed = false;
    #pendingPage: HistoryRead | null = null;
    #pendingListSync: { resetScroll: boolean } | null = null;
    readonly #scheduleReload = debounce(() => this.refreshIfStale(), REMOTE_SEARCH_DEBOUNCE_MS);
    readonly #requests = new LatestRequestController();
    readonly #scheduleSearch = debounce(() => this.#search(), REMOTE_SEARCH_DEBOUNCE_MS);

    constructor(host: StudioPageHost, hooks: HistoryHooks) {
        this.#host = host;
        this.#hooks = hooks;
        this.list = new HistoryListController(host, { job: (taskId) => hooks.jobs.byTask(taskId), loadMore: this.loadMore });
    }

    get #state() {
        return this.#host.state.history;
    }

    render(): void {
        const { ui, state } = this.#host;
        replaceChildrenFromTrustedHtml({ element: ui.historyFilters, html: renderHistoryFilters(state.history.filters) });
        const layoutLabels = getCollectionDisplayModeLabels();
        replaceChildrenFromTrustedHtml({ element: ui.historyTools, html: renderHistoryTools(layoutLabels[state.historyLayout]) });
        this.#layout = new ViewModeController({
            root: ui.history,
            button: requireStudioChild(ui.historyTools, '.studio-history-layout-toggle', HTMLButtonElement),
            modes: COLLECTION_DISPLAY_MODES,
            activeMode: state.historyLayout,
            storageKey: HISTORY_LAYOUT_STORAGE_KEY,
            labels: layoutLabels,
            icons: COLLECTION_DISPLAY_MODE_ICONS,
            getIconSync,
            onModeChanging: () => this.list.prepareLayout(),
            onModeChanged: (mode) => {
                if (mode !== 'cards' && mode !== 'list') throw new Error('Unsupported Studio history layout');
                state.historyLayout = mode;
                this.list.applyLayout();
                this.#host.announce(mode === 'cards' ? i18n.t('common.actions.cardView') : i18n.t('common.actions.listView'));
            }
        });
        this.list.attach();
        this.list.render(this.#pendingListSync?.resetScroll === true);
        this.#pendingListSync = null;
    }

    viewChanged(visible: boolean, entering = true): void {
        if (!visible && this.#layout === null) return;
        if (visible && this.#pendingPage !== null) {
            const pending = this.#pendingPage;
            this.#pendingPage = null;
            if (this.#revision.isActive(pending.revision)) this.#commitPage(pending, !entering);
        }
        if (this.#layout === null) this.render();
        this.list.setVisible(visible);
        if (!visible) return;
        if (this.#revealed && this.#pendingListSync !== null) this.#syncList(false, !entering);
        if (entering) this.list.revealVisibleRows();
        if (!this.#revealed) return;
        this.list.syncCardSurfaces();
        this.refreshIfStale();
    }

    renderCount(): void {
        syncHistoryCount(this.#host.ui.historyCount, this.#state.total, this.#revealed);
    }

    #syncList(resetScroll = false, animate = true): void {
        const shouldReset = resetScroll || this.#pendingListSync?.resetScroll === true;
        if (!this.#revealed || this.#layout === null || this.#host.state.view !== 'history') {
            this.#pendingListSync = { resetScroll: shouldReset };
            return;
        }
        this.#pendingListSync = null;
        this.list.sync({ animate, resetScroll: shouldReset });
    }

    pageRevealed(): void {
        this.#revealed = true;
        if (this.#host.state.view === 'history') this.viewChanged(true, false);
    }

    refreshIfStale(): void {
        if (!this.#host.isCurrent() || (this.#pendingPage !== null && this.#revision.isActive(this.#pendingPage.revision))) return;
        if ((!this.#state.loaded || this.#invalidated || this.#state.query !== this.#state.shownQuery || this.#state.filters !== this.#state.shownFilters) && this.#state.status === 'idle') this.#host.run('StudioHistoryLoad', async () => void (await this.#load(true)));
    }

    readonly loadMore = (): void => {
        const history = this.#state;
        if (history.status === 'error') {
            if (history.error?.retryable === false) return;
            this.#host.run('StudioHistoryRetry', async () => void (await this.#load(history.refreshFromStart || this.#invalidated)));
            return;
        }
        if (this.#invalidated || history.status !== 'idle' || history.cursor === null) return;
        this.#host.run('StudioHistoryPage', async () => void (await this.#load(false)));
    };

    search(value: string): void {
        const query = normalizeSearchDisplayQuery(value);
        if (query === this.#state.query) return;
        this.#state.query = query;
        this.#revision.invalidate();
        this.#requests.invalidate();
        this.#state.status = 'loading';
        this.#state.refreshFromStart = true;
        this.list.syncFooter();
        if (query === '') {
            this.#scheduleSearch.cancel();
            this.#search();
        } else this.#scheduleSearch();
    }

    #search(): void {
        this.#host.run('StudioHistorySearch', async () => void (await this.#load(true)));
    }

    setFilter(field: string, value: string): void {
        if (!isHistoryFilterField(field) || this.#state.filters[field] === value) return;
        const filters = { ...this.#state.filters, [field]: value };
        this.#state.filters = filters;
        this.#revision.invalidate();
        this.#scheduleSearch.cancel();
        this.#search();
    }

    toggleLayout(): void {
        this.#layout?.toggle();
    }

    track(job: StudioJob): void {
        this.list.update(job);
    }

    reload(): void {
        this.#revision.invalidate();
        if (this.#state.status === 'error' && this.#state.error?.retryable === false) return;
        if (this.#state.status === 'error') this.#state.status = 'idle';
        this.#scheduleReload();
    }

    forget(job: StudioJob): void {
        const history = this.#state;
        if (job.taskId !== null && history.ids.includes(job.taskId)) {
            history.ids = history.ids.filter((id) => id !== job.taskId);
            this.#syncList();
        }
        this.reload();
    }

    async #load(reset: boolean): Promise<boolean> {
        const history = this.#state;
        if (!reset && history.status === 'loading') return false;
        const query = history.query;
        const filters = history.filters;
        const revision = this.#revision.value;
        const cursor = reset ? null : history.cursor;
        history.status = 'loading';
        history.refreshFromStart = reset;
        this.#setSearchBusy(reset && (query !== history.shownQuery || filters !== history.shownFilters));
        if (this.#host.state.view === 'history') this.list.syncFooter();
        return (
            (await this.#requests.runLatest(async (run) => {
                try {
                    const page = await runWithAbortSignalScope([run.signal, this.#host.signal()], (signal) => this.#host.api.studio.history({ limit: PAGE_SIZE, hideUpscaledOriginals: !this.#host.state.preferences.showUpscaleOriginals, ...(cursor === null ? {} : { cursor }), ...(query === '' ? {} : { q: query }), ...(filters.operation === '' ? {} : { operation: filters.operation }), ...(filters.status === '' ? {} : { status: filters.status }), ...(filters.source === '' ? {} : { source: filters.source }) }, { signal }));
                    if (run.isStale() || !this.#host.isCurrent()) return false;
                    if (!this.#revision.isActive(revision)) return false;
                    if (query === '' && reset && page.total !== null && history.total !== page.total) {
                        history.total = page.total;
                        this.renderCount();
                    }
                    const read = { page, revision, query, filters, reset };
                    if (this.#host.state.view === 'history') this.#commitPage(read);
                    else {
                        this.#pendingPage = read;
                        history.status = 'idle';
                    }
                    return true;
                } catch (error) {
                    if (run.isStale() || !this.#host.isCurrent()) return false;
                    if (!this.#revision.isActive(revision)) return false;
                    const failure = ensureError(error);
                    if (isAbortError(failure)) {
                        history.status = 'idle';
                        return false;
                    }
                    const invalidQuery = readApiErrorDetail(failure, 'reason') === 'history_query_invalid';
                    if (!invalidQuery) this.#host.feedback.handle(failure, 'StudioHistoryLoad', { severity: 'warn' });
                    history.status = 'error';
                    history.error = { message: invalidQuery ? i18n.t('studio.history.errors.queryInvalid') : i18n.t('studio.history.loadFailed'), retryable: !invalidQuery };
                    history.loaded = true;
                    this.#syncList();
                    return false;
                } finally {
                    if (run.isCurrent() && this.#host.isCurrent()) {
                        this.#setSearchBusy(false);
                        if (!this.#revision.isActive(revision) && history.status === 'loading') {
                            history.status = 'idle';
                            this.#scheduleReload();
                        }
                    }
                }
            }, false)) ?? false
        );
    }

    #commitPage({ page, revision, query, filters, reset }: HistoryRead, animate = true): void {
        const history = this.#state;
        const ids = page.tasks.flatMap((task) => {
            const job = this.#hooks.jobs.ensureForTask(task);
            if (job === null) return [];
            this.#hooks.jobs.apply(job, task);
            return [task.taskId];
        });
        const criteriaChanged = history.shownQuery !== query || history.shownFilters !== filters;
        Object.assign(history, { ids: [...new Set(reset ? ids : [...history.ids, ...ids])], shownQuery: query, shownFilters: filters, cursor: page.nextCursor, status: 'idle', error: null, loaded: true, refreshFromStart: false });
        if (reset) {
            this.#committedRevision = revision;
            this.#hooks.jobs.prune();
        }
        this.#syncList(criteriaChanged, animate);
        if (this.#invalidated) this.#scheduleReload();
    }

    #setSearchBusy(busy: boolean): void {
        setSearchFieldLoading(this.#host.ui.searchField, busy);
    }

    dispose(): void {
        this.#requests.invalidate();
        this.#scheduleSearch.cancel();
        this.#scheduleReload.cancel();
        if (this.#state.status === 'loading') this.#state.status = 'idle';
        this.list.dispose();
    }
}

export { HISTORY_LAYOUT_STORAGE_KEY, HistoryController };
