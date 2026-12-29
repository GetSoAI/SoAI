/* SoAI - Plugins page shared sorting control and list behavior [frontend/assets/ts/pages/plugins/controllers/page/listSortingController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { normalizeSortFilterValue } from '@core/primitives/sort.ts';
import { persistCollectionSortState, requirePageControlsStorage, type PageControlsStorageInput } from '@core/pagecontrols/storageController.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { PageServicesOwnerHost } from '@core/routing/pages/basepagecore/PageServices.ts';
import type { PageUiOwnerHost } from '@core/routing/pages/basepagecore/PageUi.ts';
import type { PluginsPageControlState } from '@core/storage/types.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import { type SortDirection, type SortState } from '@core/ui/tables/sortableTable.ts';
import { createCollectionSortActions, createCollectionSortControl, normalizeCollectionSort, syncCollectionSortControls, syncSortableListIndicators, type SortControlDefinition } from '@core/uiprimitives/sortableList.ts';

type PluginsSortColumn = 'none' | 'name' | 'models' | 'status';
type PluginsListSortColumn = Exclude<PluginsSortColumn, 'none'>;

const PLUGINS_SORT_COLUMNS: readonly PluginsSortColumn[] = ['none', 'name', 'models', 'status'];
const PLUGINS_LIST_SORT_COLUMNS: readonly PluginsListSortColumn[] = ['name', 'models', 'status'];
const PLUGINS_SORT_DEFAULT_DIRECTIONS: Record<PluginsSortColumn, SortDirection> = {
    none: 'asc',
    name: 'asc',
    models: 'desc',
    status: 'asc'
};

interface PluginsListSortHost extends PageServicesOwnerHost, PageUiOwnerHost, PageDomOwnerHost {
    sortBy: string | null;
    sortOrder: SortDirection | null;
    storage: PageControlsStorageInput;
}

interface PluginsPageControlHost {
    filterProvider: string;
    filterStatus: string;
    sortBy: string | null;
    sortOrder: SortDirection | null;
    searchQuery: string;
    storage: PageControlsStorageInput;
}

const normalizePluginsSortState = (state: Pick<PluginsPageControlState, 'sortBy' | 'sortOrder'>): SortState<PluginsSortColumn> => {
    return normalizeCollectionSort(state, PLUGINS_SORT_COLUMNS, 'none', PLUGINS_SORT_DEFAULT_DIRECTIONS);
};

const createPluginsSortControlDefinition = (state: SortState<PluginsSortColumn>): SortControlDefinition<PluginsSortColumn> =>
    createCollectionSortControl('plugins-sort', state, 'none', [
        { column: 'name', label: i18n.t('plugins.sort.name') },
        { column: 'models', label: i18n.t('plugins.sort.models') },
        { column: 'status', label: i18n.t('plugins.sort.status') }
    ]);

const persistPluginsSort = (storage: PageControlsStorageInput, state: SortState<PluginsSortColumn>): void => {
    persistCollectionSortState(storage, 'plugins', state);
};

const persistPluginsFilter = (storage: PageControlsStorageInput, property: 'filterProvider' | 'filterStatus', value: string): void => {
    requirePageControlsStorage(storage).setPageControlState('plugins', { [property]: value });
};

const hydratePluginsPageControls = (host: PluginsPageControlHost): void => {
    const storage = requirePageControlsStorage(host.storage);
    const saved = storage.getPageControlState('plugins');
    const filterProvider = normalizeSortFilterValue(saved.filterProvider, ['all', 'active', 'inactive'], 'all');
    const filterStatus = normalizeSortFilterValue(saved.filterStatus, ['all', 'builtin', 'thirdparty'], 'all');
    const sort = normalizePluginsSortState(saved);
    host.filterProvider = filterProvider;
    host.filterStatus = filterStatus;
    host.sortBy = sort.column;
    host.sortOrder = sort.direction;
    host.searchQuery = '';
    const correction: Partial<PluginsPageControlState> = {};
    if (saved.filterProvider !== filterProvider) correction.filterProvider = filterProvider;
    if (saved.filterStatus !== filterStatus) correction.filterStatus = filterStatus;
    if (saved.sortBy !== sort.column) correction.sortBy = sort.column;
    if (saved.sortOrder !== sort.direction) correction.sortOrder = sort.direction;
    if (Object.keys(correction).length > 0) storage.setPageControlState('plugins', correction);
};

const getPluginsListSortValue = (plugin: PluginRecord, field: string, getStatus: (plugin: PluginRecord) => string): string | number => {
    if (field === 'models') return plugin.stats?.modelCount ?? 0;
    if (field === 'status') return getStatus(plugin);
    return toTrimmedString(plugin.displayName) || toTrimmedString(plugin.name);
};

const syncPluginsSortControls = (host: PluginsListSortHost): void => {
    const state = normalizePluginsSortState({ sortBy: host.sortBy ?? 'none', sortOrder: host.sortOrder ?? 'asc' });
    syncCollectionSortControls(host.pageDom, host, createPluginsSortControlDefinition(state), '.plugins-list-table', 'Plugins');
};

const { select: applyPluginsSortSelection, fromHeader: sortPluginsListFromHeader } = createCollectionSortActions<PluginsSortColumn, PluginsListSortHost>({
    columns: PLUGINS_SORT_COLUMNS,
    headerColumns: PLUGINS_LIST_SORT_COLUMNS,
    defaultDirections: PLUGINS_SORT_DEFAULT_DIRECTIONS,
    inactiveColumn: 'none',
    context: 'Plugins',
    commit: (host, state) => {
        persistPluginsSort(host.storage, state);
        syncPluginsSortControls(host);
    }
});

const syncPluginsListSortIndicators = (host: PageServicesOwnerHost & Pick<PluginsListSortHost, 'sortBy' | 'sortOrder'>, table: Element): void => {
    syncSortableListIndicators(host, table, 'Plugins');
};

export { applyPluginsSortSelection, createPluginsSortControlDefinition, getPluginsListSortValue, hydratePluginsPageControls, normalizePluginsSortState, persistPluginsFilter, sortPluginsListFromHeader, syncPluginsListSortIndicators, syncPluginsSortControls };
export type { PluginsListSortHost, PluginsPageControlHost, PluginsSortColumn };
