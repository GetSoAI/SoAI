/* SoAI - Attachment browser results rendered with the shared file browser table [frontend/assets/ts/features/attachmodal/browseTable.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { replaceChildrenFromTrustedHtml } from '@core/dom/html.ts';
import { resolveInputList } from '@core/dom/typedElementResolver.ts';
import { parentVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { renderFileBrowserMessageRowMarkup, renderFileBrowserParentRowMarkup, renderFileBrowserRowMarkup } from '@core/fileexplorerbrowser/rowMarkup.ts';
import type { CollectionRowsReveal } from '@core/collectionpage/rowsReveal.ts';
import { renderFileBrowserTable } from '@core/fileexplorerbrowser/tableMarkup.ts';
import { i18n } from '@core/i18n/index.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { requireSortableHeaders, updateSortableTableIndicators } from '@core/ui/tables/sortableTable.ts';
import { ATTACH_MODAL_ACTIONS } from '@features/attachmodal/actions.ts';
import type { AttachBrowseResult, AttachBrowseSortState } from '@features/attachmodal/browseRecords.ts';

interface BrowseResultsView {
    readonly path: string;
    readonly selectedKey: string | null;
    readonly sortState: AttachBrowseSortState;
    readonly animateReorder: boolean;
    readonly isSearch: boolean;
    readonly reveal?: CollectionRowsReveal | undefined;
}

const renderResultRow = (result: AttachBrowseResult): TrustedHtml => {
    const selection = result.directory?.attachable === false ? EMPTY_UI_HTML : uiHtml`<input type="checkbox" class="file-explorer-row-select" data-action="${uiAttr(ATTACH_MODAL_ACTIONS.BROWSE_SELECT)}" data-result-key="${uiAttr(result.key)}" aria-label="${uiAttr(result.title)}">`;
    const description = result.status === result.path ? '' : result.status;
    return renderFileBrowserRowMarkup({ ...result, heroIconName: null, tooltip: result.status || result.title, description, shortTypeLabel: result.typeLabel, isDirectory: result.directory !== undefined }, selection, getIconSync, ATTACH_MODAL_ACTIONS.BROWSE_OPEN, uiAttributes({ 'data-result-key': result.key }));
};

const syncBrowseSelection = (container: HTMLElement, selectedKey: string | null): void => {
    for (const checkbox of resolveInputList('.file-explorer-row-select', container, 'Attachment browser selection')) {
        const selected = checkbox.dataset['resultKey'] === selectedKey;
        checkbox.checked = selected;
        checkbox.closest('tr')?.setAttribute('aria-selected', String(selected));
    }
};

const resolveResultRowKey = (row: HTMLElement): string | null => row.dataset['resultKey'] ?? null;

const renderBrowseResultsTable = (container: HTMLElement, results: readonly AttachBrowseResult[], view: BrowseResultsView): void => {
    const { path, selectedKey, sortState, animateReorder, isSearch } = view;
    if (!(container.firstElementChild instanceof HTMLTableElement)) {
        replaceChildrenFromTrustedHtml({
            element: container,
            html: renderFileBrowserTable({ rowsBodyId: `${container.id}-rows`, sortAction: ATTACH_MODAL_ACTIONS.BROWSE_SORT, sortState, loadingLabel: i18n.t('chat.attachModal.browseLoadingTitle') })
        });
    }
    const table = container.firstElementChild;
    if (!(table instanceof HTMLTableElement)) throw new Error('Attachment browser requires a results table');
    const rows = table.tBodies[0];
    if (rows === undefined) throw new Error('Attachment browser requires a results table body');
    const scrollTop = animateReorder ? rows.scrollTop : 0;
    const motion = animateReorder ? captureReorderMotion(rows, resolveResultRowKey) : null;
    const parent = path === '/' ? EMPTY_UI_HTML : renderFileBrowserParentRowMarkup(parentVirtualPath(path), i18n.t('fileExplorer.actions.parent'), { rowOpen: ATTACH_MODAL_ACTIONS.BROWSE_UP, selectRow: ATTACH_MODAL_ACTIONS.BROWSE_SELECT }, getIconSync);
    const entries =
        results.length > 0
            ? joinUiHtml(results.map(renderResultRow))
            : renderFileBrowserMessageRowMarkup(
                  isSearch
                      ? uiHtml`<div>
            <strong class="chat-attach-empty-state-title">${i18n.t('chat.attachModal.browseNoResultsTitle')}</strong>
            <p class="chat-attach-modal-hint">${i18n.t('chat.attachModal.browseNoResultsSubtitle')}</p>
        </div>`
                      : i18n.t('fileExplorer.status.empty'),
                  'empty'
              );
    replaceChildrenFromTrustedHtml({ element: rows, html: joinUiHtml([parent, entries]) });
    rows.scrollTop = scrollTop;
    updateSortableTableIndicators({ headers: requireSortableHeaders(table, 'Attachment browser'), activeColumn: sortState.column, activeDirection: sortState.direction, host: { getIconSync } });
    syncBrowseSelection(container, selectedKey);
    view.reveal?.reveal(rows);
    motion?.play(rows);
};

export { renderBrowseResultsTable, syncBrowseSelection };
