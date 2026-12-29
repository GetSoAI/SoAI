/* SoAI - Models page shared sorting control and list behavior [frontend/assets/ts/pages/models/controllers/page/listSortingController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ResourceItem } from '@core/data/ClientDataHub.ts';
import { i18n } from '@core/i18n/index.ts';
import { persistCollectionSortState, requirePageControlsStorage, type PageControlsStorageInput } from '@core/pagecontrols/storageController.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { PageServicesOwnerHost } from '@core/routing/pages/basepagecore/PageServices.ts';
import type { PageUiOwnerHost } from '@core/routing/pages/basepagecore/PageUi.ts';
import type { ModelsPageControlState } from '@core/storage/types.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { type SortDirection, type SortState } from '@core/ui/tables/sortableTable.ts';
import { createCollectionSortActions, createCollectionSortControl, normalizeCollectionSort, syncCollectionSortControls, syncSortableListIndicators, type SortControlDefinition } from '@core/uiprimitives/sortableList.ts';
import { getModelDisplayName, getModelPlugin, getModelProvider, getModelStatus, getSortValue } from '@pages/models/controllers/modelsModelProperties.ts';
import { isModelDiscoveryItem, isModelRecord } from '@pages/models/state/modelDiscoveryState.ts';

type ModelsSortColumn = 'none' | 'name' | 'type' | 'provider' | 'plugin' | 'size' | 'status';
type ModelsListSortColumn = Exclude<ModelsSortColumn, 'none'>;

const MODELS_SORT_COLUMNS: readonly ModelsSortColumn[] = ['none', 'name', 'type', 'provider', 'plugin', 'size', 'status'];
const MODELS_LIST_SORT_COLUMNS: readonly ModelsListSortColumn[] = ['name', 'type', 'provider', 'plugin', 'size', 'status'];
const MODELS_SORT_DEFAULT_DIRECTIONS: Record<ModelsSortColumn, SortDirection> = {
    none: 'asc',
    name: 'asc',
    type: 'asc',
    provider: 'asc',
    plugin: 'asc',
    size: 'desc',
    status: 'asc'
};

interface ModelsListSortHost extends PageServicesOwnerHost, PageUiOwnerHost, PageDomOwnerHost {
    sortBy: string | null;
    sortOrder: SortDirection | null;
    filterProvider: string | null;
    storage: PageControlsStorageInput;
}

const normalizeModelsSortState = (state: Pick<ModelsPageControlState, 'sortBy' | 'sortOrder'>): SortState<ModelsSortColumn> => {
    return normalizeCollectionSort(state, MODELS_SORT_COLUMNS, 'none', MODELS_SORT_DEFAULT_DIRECTIONS);
};

const createModelsSortControlDefinition = (state: SortState<ModelsSortColumn>): SortControlDefinition<ModelsSortColumn> =>
    createCollectionSortControl('models-sort', state, 'none', [
        { column: 'name', label: i18n.t('models.sort.byName') },
        { column: 'type', label: i18n.t('models.sort.byType') },
        { column: 'provider', label: i18n.t('models.sort.byProvider') },
        { column: 'plugin', label: i18n.t('models.sort.byPlugin') },
        { column: 'status', label: i18n.t('models.sort.byStatus') },
        { column: 'size', label: i18n.t('models.sort.bySize') }
    ]);

const persistModelsSort = (storage: PageControlsStorageInput, state: SortState<ModelsSortColumn>): void => {
    persistCollectionSortState(storage, 'models', state);
};

const persistModelsProviderFilter = (storage: PageControlsStorageInput, filterProvider: string): void => {
    requirePageControlsStorage(storage).setPageControlState('models', { filterProvider });
};

const getModelsListSortValue = (host: { stateManager: { status: { normalizeStatus(status: JsonValue | null | undefined): string } } }, model: ResourceItem | null | undefined, field: string): string | number => {
    if (isModelDiscoveryItem(model)) return field === 'name' ? model.name : field === 'plugin' ? model.plugin : '';
    if (!isModelRecord(model)) return '';
    return getSortValue({
        model,
        field,
        getModelPlugin: (item) => getModelPlugin(item),
        getModelProvider: (item) => getModelProvider(item),
        getModelStatus: (item) => getModelStatus(host.stateManager.status, item),
        getModelDisplayName: (item) => getModelDisplayName(item)
    });
};

const syncModelsSortControls = (host: ModelsListSortHost): void => {
    const state = normalizeModelsSortState({ sortBy: host.sortBy ?? 'none', sortOrder: host.sortOrder ?? 'asc' });
    syncCollectionSortControls(host.pageDom, host, createModelsSortControlDefinition(state), '.models-list-table', 'Models');
};

const { select: applyModelsSortSelection, fromHeader: sortModelsListFromHeader } = createCollectionSortActions<ModelsSortColumn, ModelsListSortHost>({
    columns: MODELS_SORT_COLUMNS,
    headerColumns: MODELS_LIST_SORT_COLUMNS,
    defaultDirections: MODELS_SORT_DEFAULT_DIRECTIONS,
    inactiveColumn: 'none',
    context: 'Models',
    commit: (host, state) => {
        persistModelsSort(host.storage, state);
        syncModelsSortControls(host);
    }
});

const syncModelsListSortIndicators = (host: PageServicesOwnerHost & Pick<ModelsListSortHost, 'sortBy' | 'sortOrder'>, table: Element): void => {
    syncSortableListIndicators(host, table, 'Models');
};

export { applyModelsSortSelection, createModelsSortControlDefinition, getModelsListSortValue, normalizeModelsSortState, persistModelsProviderFilter, sortModelsListFromHeader, syncModelsListSortIndicators, syncModelsSortControls };
export type { ModelsListSortHost, ModelsSortColumn };
