/* SoAI - Shared file browser table and status bar markup [frontend/assets/ts/core/fileexplorerbrowser/tableMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setPresenceHidden } from '@core/animations/presence/public.ts';
import type { FileExplorerSortColumn } from '@core/fileexplorerbrowser/entrySorting.ts';
import { setCalloutMessage } from '@core/ui/callout.ts';

import { renderFileBrowserLoadingRowMarkup } from '@core/fileexplorerbrowser/rowMarkup.ts';
import type { DirectoryListingBrowserState } from '@core/fileexplorerbrowser/types.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml, uiText } from '@core/security/uiHtml.ts';
import type { SortState } from '@core/ui/tables/sortableTable.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';

interface FileBrowserTableOptions {
    readonly tableId?: string | undefined;
    readonly rowsBodyId: string;
    readonly sortAction: string;
    readonly sortState: SortState<FileExplorerSortColumn>;
    readonly loadingLabel: string;
    readonly selection?: { readonly id: string; readonly action: string; readonly label: string } | undefined;
}

interface FileBrowserStatusBarOptions {
    readonly idPrefix: string;
    readonly selection: boolean;
}

interface FileBrowserListingStatusElements {
    readonly resultBadge: HTMLElement;
    readonly resultCount: HTMLElement;
    readonly listingStatus: HTMLElement;
}

const renderSortableHeader = (options: FileBrowserTableOptions, column: FileExplorerSortColumn, label: string): TrustedHtml => {
    const active = options.sortState.column === column;
    const direction = active ? (options.sortState.direction === 'asc' ? 'ascending' : 'descending') : 'none';
    return uiHtml`<th class="${uiAttr(`sortable${active ? ' is-active' : ''}`)}" data-action="${uiAttr(options.sortAction)}" data-sort="${uiAttr(column)}" tabindex="0" role="columnheader" aria-sort="${uiAttr(direction)}" ${renderLabelAttributes(label)}>${uiText(label)} <span class="sort-indicator"></span></th>`;
};

const renderFileBrowserTable = (options: FileBrowserTableOptions): TrustedHtml => {
    const selection = options.selection ? uiHtml`<input id="${uiAttr(options.selection.id)}" type="checkbox" data-action="${uiAttr(options.selection.action)}" aria-label="${uiAttr(options.selection.label)}">` : EMPTY_UI_HTML;
    const columns = joinUiHtml(Array.from({ length: 4 }, () => uiHtml`<col class="file-explorer-table-col file-explorer-table-col--data">`));
    return uiHtml`<table${uiAttributes({ id: options.tableId })} class="file-explorer-table"><colgroup><col class="file-explorer-table-col file-explorer-table-col--select">${columns}</colgroup><thead><tr><th class="file-explorer-table-select-col">${selection}</th>${renderSortableHeader(options, 'name', i18n.t('fileExplorer.table.name'))}${renderSortableHeader(options, 'type', i18n.t('fileExplorer.table.type'))}${renderSortableHeader(options, 'size', i18n.t('fileExplorer.table.size'))}${renderSortableHeader(options, 'modified', i18n.t('fileExplorer.table.modified'))}</tr></thead><tbody id="${uiAttr(options.rowsBodyId)}" class="file-explorer-rows-body">${renderFileBrowserLoadingRowMarkup(options.loadingLabel)}</tbody></table>`;
};

const renderFileBrowserStatusBar = (options: FileBrowserStatusBarOptions): TrustedHtml => {
    const selection = options.selection ? uiHtml`<span id="${uiAttr(`${options.idPrefix}-selection-status`)}" class="ui-badge ui-badge--compact file-explorer-status-bar__badge file-explorer-status-bar__badge--selection u-hidden"><span class="file-explorer-status-bar__label">${uiText(i18n.t('fileExplorer.labels.selected'))}</span><span id="${uiAttr(`${options.idPrefix}-selection-count`)}" class="file-explorer-status-bar__value">0</span></span>` : EMPTY_UI_HTML;
    return uiHtml`<div class="file-explorer-status-bar" data-presence-morph role="status" aria-label="${uiAttr(i18n.t('fileExplorer.aria.statusBar'))}"><span id="${uiAttr(`${options.idPrefix}-listing-status`)}" class="file-explorer-status-bar__message" data-presence data-presence-atomic hidden></span>${selection}<span id="${uiAttr(`${options.idPrefix}-result-badge`)}" class="ui-badge ui-badge--compact file-explorer-status-bar__badge" data-presence data-presence-atomic><span class="file-explorer-status-bar__label">${uiText(i18n.t('fileExplorer.labels.results'))}</span><span id="${uiAttr(`${options.idPrefix}-result-count`)}" class="file-explorer-status-bar__value">---</span></span></div>`;
};

const renderFileBrowserListingStatus = (elements: FileBrowserListingStatusElements, state: DirectoryListingBrowserState): void => {
    const element = elements.listingStatus;
    element.dataset['listingFreshness'] = state.freshness;
    const label = !state.isLoading && state.query && state.truncated ? i18n.t('fileExplorer.labels.resultsTruncated') : '';
    const searching = state.isLoading && state.query.length > 0;
    setPresenceHidden(elements.resultBadge, searching);
    if (!searching) elements.resultCount.textContent = state.isLoading ? i18n.t('statusCatalog.default.loading') : `${String(state.total)}${state.query && state.truncated ? '+' : ''}`;
    setCalloutMessage({ surface: element, message: state.errorMessage ? `${state.errorMessage} ${label}`.trim() : label, visibility: 'hiddenAttribute' });
    setTooltipText(element, state.errorMessage ? `${state.errorMessage} ${label}` : label);
};

export { renderFileBrowserListingStatus, renderFileBrowserStatusBar, renderFileBrowserTable };
export type { FileBrowserListingStatusElements, FileBrowserStatusBarOptions, FileBrowserTableOptions };
