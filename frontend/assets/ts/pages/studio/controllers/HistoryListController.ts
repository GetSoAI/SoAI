/* SoAI - Studio history list rendering, grouping and lazy media [frontend/assets/ts/pages/studio/controllers/HistoryListController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';
import { insertWithPresence, isPresenceExiting, removeWithPresence, requestPresenceEnter } from '@core/animations/presence/public.ts';
import { replaceContentWithFade } from '@core/animations/contentReplacement.ts';
import { armCollectionCardRevealTargetsForCommit, clearCollectionCardRevealTarget, COLLECTION_CARD_REVEAL_LIMIT, revealVisibleCollectionItems } from '@core/collectionpage/cardReveal.ts';
import { createBackwardRange, createForwardRange, createInitialRange, reconcileRangeAfterDataChange, type CollectionRange } from '@core/data/boundedcollectionrenderer/range.ts';
import { patchHistoryRow, syncHistoryBack } from '@pages/studio/rendering/historyRowWidget.ts';
import { readCollectionAnchorOffset, resolveCollectionScrollRoot, restoreCollectionAnchorOffset } from '@core/data/boundedcollectionrenderer/scrollRoot.ts';
import { checkerboardService } from '@core/dom/dom.ts';
import { PANE_RELAYOUT_EVENT } from '@core/layout/paneRelayout.ts';
import { debounce } from '@core/primitives/timing.ts';
import { syncStableCheckerboardClasses } from '@core/dom/checkerboardAssignment.ts';
import { measureViewportBox } from '@core/layout/elementGeometry.ts';
import { commitAfterStudioExit } from '@pages/studio/services/exitMotionDomain.ts';
import { HistoryThumbnails } from '@pages/studio/services/historyThumbnailsDomain.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { hasHistoryFilters, historyGroup, historySummary } from '@pages/studio/mappers/historyPresentationDomain.ts';
import { captureHistoryAnchor, captureHistoryMotion, departingHistoryElements, HISTORY_ITEM_SELECTOR, historyElements, restoreHistoryAnchor, syncHistoryGroups, visibleHistoryItems, type HistoryScrollAnchor } from '@pages/studio/rendering/historyGroupsWidget.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { replaceChildrenFromTrustedHtml } from '@core/dom/html.ts';
import { optionalStudioChild } from '@pages/studio/dom.ts';
import { syncHistoryActions } from '@pages/studio/rendering/historyActionsWidget.ts';
import { updateStudioDisclosureText } from '@pages/studio/rendering/composerElementsWidget.ts';
import { historyEmptyText, renderHistoryFooter, renderHistoryItem, renderHistoryLoading } from '@pages/studio/rendering/historyWidget.ts';

const CARD_SURFACE_RESIZE_MS = 150;

interface HistoryListHooks {
    job(taskId: string): StudioJob | null;
    loadMore(): void;
}

class HistoryListController {
    readonly #host: StudioPageHost;
    readonly #hooks: HistoryListHooks;
    readonly #list: HTMLElement;
    readonly #thumbnails: HistoryThumbnails;
    readonly #rows = new Map<string, HTMLElement>();
    #range: CollectionRange | null = null;
    #anchor: { row: HTMLElement; offset: number } | null = null;
    #observedCursor: string | null = null;
    #scrollRoot: HTMLElement | null = null;
    readonly #resize: ResizeObserver;
    readonly #cardGroups = new Set<HTMLElement>();
    readonly syncCardSurfaces = (): void => {
        if (this.#host.state.historyLayout !== 'cards' || this.#host.state.view !== 'history' || !this.#host.isCurrent()) return;
        const groups = new Set(historyElements(this.#list, '.studio-history-group-items'));
        for (const group of this.#cardGroups) {
            if (groups.has(group)) continue;
            checkerboardService.disconnect(checkerboardService.getContainerId(group));
            this.#cardGroups.delete(group);
        }
        for (const group of groups) {
            checkerboardService.updateCheckerboard(group, '.studio-history-item');
            this.#cardGroups.add(group);
        }
    };
    readonly #scheduleCardSurfaces = debounce(this.syncCardSurfaces, CARD_SURFACE_RESIZE_MS);
    #paneWidth = 0;
    #pager: IntersectionObserver | null = null;

    constructor(host: StudioPageHost, hooks: HistoryListHooks) {
        this.#host = host;
        this.#hooks = hooks;
        this.#list = host.ui.history;
        this.#thumbnails = new HistoryThumbnails(host, hooks.job);
        this.#resize = new ResizeObserver((entries) => {
            this.#syncScrollRoot();
            const width = entries[0]?.contentRect.width ?? 0;
            if (width === this.#paneWidth) return;
            this.#paneWidth = width;
            if (host.state.historyLayout === 'cards') this.#scheduleCardSurfaces();
        });
    }

    attach(): void {
        const { defaultView } = this.#host.documentRef;
        if (defaultView !== null) this.#host.listen(defaultView, PANE_RELAYOUT_EVENT, this.syncCardSurfaces);
        this.#resize.observe(this.#host.ui.section);
        this.#syncScrollRoot();
    }

    #create(id: string, job: StudioJob, nowMs: number): HTMLElement {
        const { documentRef, state } = this.#host;
        const row = requireSingleRootElement({ documentRef, html: renderHistoryItem(job, { catalog: state.catalog, nowMs }) });
        syncHistoryActions(row, job, state.historyLayout, state.access);
        this.#rows.set(id, row);
        this.#thumbnails.observe(row);
        return row;
    }

    render(resetScroll = false): void {
        this.#thumbnails.setActive(this.#host.state.view === 'history');
        if (this.#host.state.history.loaded) this.sync({ resetScroll });
        else commitAfterStudioExit(this.#host, this.#list, [], () => replaceChildrenFromTrustedHtml({ element: this.#list, html: renderHistoryLoading() }));
    }

    prepareLayout(): void {
        for (const row of historyElements(this.#list, '.entering')) clearCollectionCardRevealTarget(row);
        const root = this.#scrollRoot ?? this.#host.ui.stageScroll;
        const row = visibleHistoryItems(this.#list, root, 1)[0];
        this.#anchor = row === undefined ? null : { row, offset: readCollectionAnchorOffset(root, row) };
    }

    applyLayout(): void {
        const root = this.#scrollRoot ?? this.#host.ui.stageScroll;
        const anchor = this.#anchor;
        this.#anchor = null;
        this.syncActions();
        if (anchor !== null) restoreCollectionAnchorOffset(root, anchor.row, anchor.offset);
        this.#syncSurfaces();
        this.revealVisibleRows();
    }

    revealVisibleRows(): void {
        const root = this.#scrollRoot ?? this.#host.ui.stageScroll;
        if (this.#list.isConnected) revealVisibleCollectionItems(this.#list, root, visibleHistoryItems(this.#list, root, COLLECTION_CARD_REVEAL_LIMIT));
        else armCollectionCardRevealTargetsForCommit(historyElements(this.#list, HISTORY_ITEM_SELECTOR).slice(0, COLLECTION_CARD_REVEAL_LIMIT));
    }

    syncActions(): void {
        for (const [id, row] of this.#rows) {
            const job = this.#hooks.job(id);
            if (job !== null) syncHistoryActions(row, job, this.#host.state.historyLayout, this.#host.state.access);
        }
    }

    setVisible(visible: boolean): void {
        this.#thumbnails.setActive(visible);
        if (!visible) historyElements(this.#list, '.entering').forEach(clearCollectionCardRevealTarget);
    }

    #syncSurfaces(): void {
        if (this.#host.state.historyLayout === 'cards') this.syncCardSurfaces();
        else syncStableCheckerboardClasses(historyElements(this.#list, HISTORY_ITEM_SELECTOR));
    }

    sync(options: { animate?: boolean; resetScroll?: boolean } = {}): void {
        const ids = this.#host.state.history.ids;
        const anchor = this.#captureAnchor();
        const index = anchor === null ? -1 : ids.indexOf(anchor.id);
        this.#range = options.resetScroll === true || this.#range === null ? createInitialRange(ids.length) : reconcileRangeAfterDataChange(this.#range, ids.length, index < 0 ? null : index);
        const departing = departingHistoryElements(this.#list, new Set(this.#mountedIds()));
        departing.forEach((element) => this.#releaseFocus(element));
        commitAfterStudioExit(this.#host, this.#list, options.animate === true ? departing : [], () => this.#commit(options, this.#captureAnchor()));
    }

    #releaseFocus(element: HTMLElement): void {
        if (element.contains(this.#host.documentRef.activeElement)) optionalStudioChild(this.#host.ui.section, '#studio-view-history', HTMLElement)?.focus({ preventScroll: true });
    }

    #captureAnchor(): HistoryScrollAnchor | null {
        const root = this.#scrollRoot ?? this.#host.ui.stageScroll;
        return this.#host.state.view === 'history' ? captureHistoryAnchor(this.#list, root) : null;
    }

    #mountedIds(): readonly string[] {
        const range = this.#range;
        return range === null ? [] : this.#host.state.history.ids.slice(range.start, range.end);
    }

    #commit(options: { animate?: boolean; resetScroll?: boolean }, anchor: HistoryScrollAnchor | null): void {
        const list = this.#list;
        const ids = this.#mountedIds();
        const mounted = options.animate === true ? historyElements(list, HISTORY_ITEM_SELECTOR) : [];
        const changed = mounted.length !== ids.length || mounted.some((row, index) => row.dataset['history'] !== ids[index]);
        const motion = mounted.length > 0 && changed ? captureHistoryMotion(list) : null;
        optionalStudioChild(list, ':scope > .studio-history-loading', HTMLElement)?.remove();
        const wanted = new Set(ids);
        for (const [id, row] of this.#rows) {
            if (wanted.has(id)) continue;
            this.#releaseFocus(row);
            this.#rows.delete(id);
            this.#thumbnails.unobserve(row);
            row.remove();
        }
        const footer = this.#footer();
        const added: HTMLElement[] = [];
        const groups = new Map<string, { label: string; rows: HTMLElement[] }>();
        const now = Date.now();
        for (const id of ids) {
            const job = this.#hooks.job(id);
            if (job?.task == null) continue;
            const date = historyGroup(job.task.createdAtMs, now);
            const group = groups.get(date.key) ?? { label: date.label, rows: [] };
            groups.set(date.key, group);
            const known = this.#rows.get(id);
            const row = known ?? this.#create(id, job, now);
            group.rows.push(row);
            if (known === undefined) added.push(row);
        }
        syncHistoryGroups(list, groups, footer);
        if (motion !== null) added.forEach((row) => requestPresenceEnter(row, false));
        this.#syncEmpty(footer);
        this.#syncSurfaces();
        if (options.resetScroll === true && this.#host.state.view === 'history') this.#resetScroll();
        else if (anchor !== null) restoreHistoryAnchor(this.#scrollRoot ?? this.#host.ui.stageScroll, this.#rows.get(anchor.id), anchor);
        this.syncFooter();
        motion?.play();
        if (motion === null && options.animate === true && added.length > 0) revealVisibleCollectionItems(list, this.#scrollRoot ?? this.#host.ui.stageScroll, added);
    }

    #resetScroll(): void {
        const stage = this.#host.ui.stageScroll;
        const root = this.#scrollRoot;
        if (root === stage) stage.scrollTop = 0;
        else if (root !== null) {
            const offset = measureViewportBox(stage).top - measureViewportBox(root).top;
            if (offset < 0) root.scrollTop += offset;
        }
    }

    #syncEmpty(footer: HTMLElement): void {
        const history = this.#host.state.history;
        let empty = optionalStudioChild(this.#list, ':scope > .studio-history-empty', HTMLElement);
        if (history.ids.length > 0) {
            empty?.remove();
            return;
        }
        if (history.cursor !== null || history.status !== 'idle') {
            if (empty !== null && !isPresenceExiting(empty)) removeWithPresence(empty);
            return;
        }
        const text = historyEmptyText(history.shownQuery, hasHistoryFilters(history.shownFilters));
        if (empty !== null) {
            insertWithPresence(this.#list, empty);
            updateStudioDisclosureText(empty, text);
            return;
        }
        empty = this.#host.documentRef.createElement('div');
        empty.className = 'ui-empty-state--simple studio-history-empty';
        empty.textContent = text;
        insertWithPresence(this.#list, empty, footer);
    }

    #footer(): HTMLElement {
        const existing = optionalStudioChild(this.#list, ':scope > .studio-history-footer', HTMLElement);
        if (existing !== null) return existing;
        const footer = this.#host.documentRef.createElement('div');
        footer.className = 'studio-history-footer';
        return this.#list.appendChild(footer);
    }

    syncFooter(): void {
        const history = this.#host.state.history;
        if (!history.loaded) return;
        const footer = this.#footer();
        const isPaging = history.status === 'loading' && !history.refreshFromStart;
        const more = this.#range !== null && this.#range.end < history.ids.length;
        const type = history.status === 'error' ? 'error' : more || history.cursor !== null || isPaging ? 'paging' : 'end';
        const markup = renderHistoryFooter(type, history.error, type === 'end' ? historySummary(history, this.#hooks.job) : '');
        const previous = footer.dataset['markup'] ?? '';
        const moved = footer.classList.contains('studio-history-footer--error') !== (type === 'error');
        const motion = moved ? captureHistoryMotion(this.#list) : null;
        if (previous !== markup.html) {
            footer.dataset['markup'] = markup.html;
            replaceContentWithFade(footer, markup.html, () => replaceChildrenFromTrustedHtml({ element: footer, html: markup }), previous, previous !== '' && !moved);
        }
        footer.classList.toggle('studio-history-footer--error', type === 'error');
        setAriaBusy(footer, isPaging);
        if (type === 'error' && this.#list.firstElementChild !== footer) this.#list.prepend(footer);
        if (type !== 'error' && this.#list.lastElementChild !== footer) this.#list.append(footer);
        motion?.play();
        if (history.status === 'error' || (history.status === 'loading' && history.refreshFromStart)) this.#observedCursor = null;
        syncHistoryBack(this.#list, (this.#range?.start ?? 0) > 0);
        if (history.status === 'idle' && (more || history.cursor !== null)) this.#armPager(footer, `${String(this.#range?.end)}:${history.cursor ?? ''}`);
    }

    #syncScrollRoot(): void {
        const root = resolveCollectionScrollRoot(this.#host.ui.stageScroll);
        const element = root instanceof HTMLElement ? root : null;
        if (element === this.#scrollRoot) return;
        this.#scrollRoot = element;
        this.#pager?.disconnect();
        this.#pager = null;
        this.#observedCursor = null;
        this.#thumbnails.setScrollRoot(element);
        if (this.#host.state.history.loaded) this.syncFooter();
    }

    #armPager(footer: HTMLElement, cursor: string): void {
        if (this.#observedCursor === cursor) return;
        this.#observedCursor = cursor;
        this.#pager ??= new IntersectionObserver(
            (entries, observer) => {
                if (observer !== this.#pager) return;
                const history = this.#host.state.history;
                if (history.status === 'idle' && this.#host.state.view === 'history' && entries.some((entry) => entry.isIntersecting)) this.forward();
            },
            { root: this.#scrollRoot, rootMargin: '0px 0px 420px 0px' }
        );
        this.#pager.unobserve(footer);
        this.#pager.observe(footer);
    }

    forward(): void {
        const range = this.#range;
        const total = this.#host.state.history.ids.length;
        if (range === null || range.end >= total) this.#hooks.loadMore();
        else {
            this.#range = createForwardRange(range, total);
            commitAfterStudioExit(this.#host, this.#list, [], () => this.#commit({}, this.#captureAnchor()));
        }
    }

    backward(): void {
        if (this.#range === null || this.#range.start === 0) return;
        this.#range = createBackwardRange(this.#range, this.#host.state.history.ids.length);
        commitAfterStudioExit(this.#host, this.#list, [], () => this.#commit({}, null));
        this.#resetScroll();
        optionalStudioChild(this.#list, '.studio-history-open', HTMLElement)?.focus({ preventScroll: true });
    }
    update(job: StudioJob): void {
        const row = job.taskId === null ? null : (this.#rows.get(job.taskId) ?? null);
        if (row === null) return;
        patchHistoryRow(row, job, this.#host.state.catalog, this.#host.state.historyLayout, this.#host.state.access);
        this.#thumbnails.update(row);
    }
    dispose(): void {
        commitAfterStudioExit(this.#host, this.#list, [], () => this.#rows.clear());
        this.#resize.disconnect();
        this.#scheduleCardSurfaces.cancel();
        for (const group of this.#cardGroups) checkerboardService.disconnect(checkerboardService.getContainerId(group));
        this.#cardGroups.clear();
        this.#thumbnails.reset();
        this.#pager?.disconnect();
    }
}
export { HistoryListController };
