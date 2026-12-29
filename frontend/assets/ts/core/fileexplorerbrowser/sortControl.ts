/* SoAI - Shared file browser sort control and indicators [frontend/assets/ts/core/fileexplorerbrowser/sortControl.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { FileBrowserGetIconSync } from '@core/fileexplorerbrowser/chromeContracts.ts';
import type { FileExplorerSortColumn } from '@core/fileexplorerbrowser/entrySorting.ts';
import { i18n } from '@core/i18n/index.ts';
import { requireSortableHeaders, updateSortableTableIndicators, type SortState } from '@core/ui/tables/sortableTable.ts';
import { syncSortControl, type SortControlDefinition } from '@core/uiprimitives/sortableList.ts';

interface FileBrowserSortControlOptions {
    readonly id: string;
    readonly className: string;
    readonly shellClassName: string;
    readonly ariaLabel: string;
    readonly hidden: boolean;
}

interface FileBrowserSortIndicators {
    readonly table: Element;
    readonly contextLabel: string;
    readonly sortSelect: HTMLSelectElement;
    readonly state: SortState<FileExplorerSortColumn>;
    readonly definition: SortControlDefinition<FileExplorerSortColumn>;
    readonly getIconSync: FileBrowserGetIconSync;
}

const createFileBrowserSortControlDefinition = (state: SortState<FileExplorerSortColumn>, options: FileBrowserSortControlOptions): SortControlDefinition<FileExplorerSortColumn> => ({
    id: options.id,
    className: options.className,
    shellClassName: options.hidden ? `${options.shellClassName} u-hidden` : options.shellClassName,
    state,
    prefix: i18n.t('common.filters.sortBy'),
    ascendingLabel: i18n.t('common.sorting.ascending'),
    descendingLabel: i18n.t('common.sorting.descending'),
    attributes: { 'aria-label': options.ariaLabel, hidden: options.hidden },
    options: [
        { column: 'name', label: i18n.t('fileExplorer.table.name') },
        { column: 'type', label: i18n.t('fileExplorer.table.type') },
        { column: 'size', label: i18n.t('fileExplorer.table.size') },
        { column: 'modified', label: i18n.t('fileExplorer.table.modified') }
    ]
});

const syncFileBrowserSortIndicators = (indicators: FileBrowserSortIndicators): void => {
    updateSortableTableIndicators({
        headers: requireSortableHeaders(indicators.table, indicators.contextLabel),
        activeColumn: indicators.state.column,
        activeDirection: indicators.state.direction,
        host: { getIconSync: indicators.getIconSync }
    });
    syncSortControl(indicators.sortSelect, indicators.definition);
};

export { createFileBrowserSortControlDefinition, syncFileBrowserSortIndicators };
export type { FileBrowserSortControlOptions, FileBrowserSortIndicators };
