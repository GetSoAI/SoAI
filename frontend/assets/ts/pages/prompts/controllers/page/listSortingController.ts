/* SoAI - Prompts page shared sorting control and list behavior [frontend/assets/ts/pages/prompts/controllers/page/listSortingController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ResourceItem } from '@core/data/ClientDataHub.ts';
import { i18n } from '@core/i18n/index.ts';
import { persistCollectionSortState, requirePageControlsStorage } from '@core/pagecontrols/storageController.ts';
import type { PromptsPageControlState } from '@core/storage/types.ts';
import type { ColorToolkitInterface } from '@pages/prompts/contracts/contracts.ts';
import type { PromptsRuntimeContext } from '@pages/prompts/controllers/page/contracts.ts';
import { type SortDirection, type SortState } from '@core/ui/tables/sortableTable.ts';
import { createCollectionSortActions, createCollectionSortControl, normalizeCollectionSort, syncCollectionSortControls, syncSortableListIndicators, type SortControlDefinition, type SortableListHost } from '@core/uiprimitives/sortableList.ts';

type PromptsSortColumn = 'none' | 'date' | 'name' | 'color';
type PromptsListSortColumn = 'name' | 'date';

const PROMPTS_SORT_COLUMNS: readonly PromptsSortColumn[] = ['none', 'date', 'name', 'color'];
const PROMPTS_LIST_SORT_COLUMNS: readonly PromptsListSortColumn[] = ['name', 'date'];
const PROMPTS_SORT_DEFAULT_DIRECTIONS: Record<PromptsSortColumn, SortDirection> = { none: 'asc', date: 'desc', name: 'asc', color: 'asc' };

const normalizePromptsSortState = (state: Pick<PromptsPageControlState, 'sortBy' | 'sortOrder'>): SortState<PromptsSortColumn> => {
    return normalizeCollectionSort(state, PROMPTS_SORT_COLUMNS, 'none', PROMPTS_SORT_DEFAULT_DIRECTIONS);
};

const createPromptsSortControlDefinition = (state: SortState<PromptsSortColumn>): SortControlDefinition<PromptsSortColumn> =>
    createCollectionSortControl('prompts-sort', state, 'none', [
        { column: 'date', label: i18n.t('prompts.sort.date') },
        { column: 'name', label: i18n.t('prompts.sort.name') },
        { column: 'color', label: i18n.t('prompts.sort.color') }
    ]);

const hydratePromptsPageControls = (host: PromptsRuntimeContext): void => {
    const storage = requirePageControlsStorage(host.owners.storage);
    const saved = storage.getPageControlState('prompts');
    const sort = normalizePromptsSortState(saved);
    host.controls.setSortBy(sort.column);
    host.controls.setSortOrder(sort.direction);
    host.controls.setSearchQuery('');
    if (saved.sortBy !== sort.column || saved.sortOrder !== sort.direction) storage.setPageControlState('prompts', { sortBy: sort.column, sortOrder: sort.direction });
};

const persistPromptsSort = (host: PromptsRuntimeContext, state: SortState<PromptsSortColumn>): void => {
    persistCollectionSortState(host.owners.storage, 'prompts', state);
};

const getColorSortRank = (colorToolkit: ColorToolkitInterface, color: string | null): number => {
    const normalized = colorToolkit.normalize(color);
    const key = normalized?.toLowerCase() ?? 'none';
    const index = colorToolkit.groups.findIndex((group) => group.key === key);
    return index < 0 ? colorToolkit.groups.length : index;
};

const getPromptsListSortValue = (item: ResourceItem, field: string, colorToolkit: ColorToolkitInterface): string | number => {
    if (field === 'name') return typeof item.name === 'string' ? item.name : '';
    if (field === 'color') return getColorSortRank(colorToolkit, typeof item['color'] === 'string' ? item['color'] : null);
    const value = item['modifiedAtMs'];
    if (typeof value !== 'number') {
        throw new TypeError('Prompts date sorting requires a normalized modifiedAtMs timestamp');
    }
    return value;
};

const syncPromptsSortControls = (host: PromptsRuntimeContext): void => {
    const state = normalizePromptsSortState({ sortBy: host.controls.getSortBy() ?? 'none', sortOrder: host.controls.getSortOrder() ?? 'asc' });
    syncCollectionSortControls(host.owners.pageDom, { services: host.owners.services, sortBy: state.column, sortOrder: state.direction }, createPromptsSortControlDefinition(state), '.prompts-list-table', 'Prompts');
};

interface PromptsListSortHost extends SortableListHost {
    runtime: PromptsRuntimeContext;
}

const createPromptsSortHost = (runtime: PromptsRuntimeContext): PromptsListSortHost => ({
    runtime,
    services: runtime.owners.services,
    get sortBy() {
        return runtime.controls.getSortBy();
    },
    set sortBy(value) {
        runtime.controls.setSortBy(value ?? 'none');
    },
    get sortOrder() {
        return runtime.controls.getSortOrder();
    },
    set sortOrder(value) {
        runtime.controls.setSortOrder(value);
    }
});

const promptsSortActions = createCollectionSortActions<PromptsSortColumn, PromptsListSortHost>({
    columns: PROMPTS_SORT_COLUMNS,
    headerColumns: PROMPTS_LIST_SORT_COLUMNS,
    defaultDirections: PROMPTS_SORT_DEFAULT_DIRECTIONS,
    inactiveColumn: 'none',
    context: 'Prompts',
    commit: (host, state) => {
        persistPromptsSort(host.runtime, state);
        syncPromptsSortControls(host.runtime);
    }
});

const applyPromptsSortSelection = (host: PromptsRuntimeContext, requestedColumn: string): void => {
    promptsSortActions.select(createPromptsSortHost(host), requestedColumn, host.operations.reapplyCollection);
};

const sortPromptsListFromHeader = (host: PromptsRuntimeContext, actionElement: HTMLElement): void => {
    promptsSortActions.fromHeader(createPromptsSortHost(host), actionElement, host.operations.reapplyCollection);
};

const applyPromptsListSortIndicators = (host: PromptsRuntimeContext, table: Element): void => {
    syncSortableListIndicators({ services: host.owners.services, sortBy: host.controls.getSortBy(), sortOrder: host.controls.getSortOrder() }, table, 'Prompts');
};

export { applyPromptsListSortIndicators, applyPromptsSortSelection, createPromptsSortControlDefinition, getPromptsListSortValue, hydratePromptsPageControls, normalizePromptsSortState, sortPromptsListFromHeader, syncPromptsSortControls };
export type { PromptsSortColumn };
