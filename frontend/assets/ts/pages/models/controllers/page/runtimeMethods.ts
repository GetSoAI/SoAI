/* SoAI - Models page runtime methods [frontend/assets/ts/pages/models/controllers/page/runtimeMethods.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getCatalogModel, isModelDiscoveryItem } from '@pages/models/state/modelDiscoveryState.ts';
import { isObject } from '@core/typeGuards.ts';
import type { ResourceIncomingObject, ResourceIncomingValue, ResourceItem } from '@core/data/ClientDataHub.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import { getModelPlugin } from '@pages/models/controllers/modelsModelProperties.ts';
import { normalizeModelRecordStrict } from '@pages/models/controllers/page/state.ts';

const normalizeModelItems = (items: ReadonlyArray<ResourceItem>, context: string): ResourceItem[] => {
    const models: ResourceItem[] = [];
    for (const item of items) {
        models.push(isModelDiscoveryItem(item) ? item : normalizeModelRecordStrict(item, context));
    }
    return models;
};

const renderModelsItemsForRuntime = (dependencies: { getFilteredItems: () => ReadonlyArray<ResourceItem>; getAllItems: () => ReadonlyArray<ResourceItem>; syncAuthoritativeModelCount: (modelCount: number) => void; renderCollection: (payload: { filteredItems: ResourceItem[]; allItems: ResourceItem[] }) => void }): void => {
    const filteredItems = normalizeModelItems(dependencies.getFilteredItems(), 'ModelsPage.renderModelsItems.filtered');
    const allItems = normalizeModelItems(dependencies.getAllItems(), 'ModelsPage.renderModelsItems.all');
    dependencies.syncAuthoritativeModelCount(allItems.filter(getCatalogModel).length);
    dependencies.renderCollection({ filteredItems, allItems });
};

const loadModelsPluginsForRuntime = async <
    TStore extends {
        ensureLoaded: (options?: { force?: boolean }) => Promise<ReadonlyArray<PluginRecord>>;
    }
>(
    dependencies: {
        catalogStore: TStore;
        collection: { getAll(): ResourceItem[] } | null;
        applyPluginSnapshot: (storeRef: TStore, options: { plugins: ReadonlyArray<PluginRecord>; reapply: boolean }) => void;
    },
    options: { force?: boolean } = {}
): Promise<PluginRecord[]> => {
    const ensureOptions = typeof options.force === 'boolean' ? { force: options.force } : undefined;
    const plugins = await dependencies.catalogStore.ensureLoaded(ensureOptions);
    const reapply = dependencies.collection ? dependencies.collection.getAll().length > 0 : false;
    dependencies.applyPluginSnapshot(dependencies.catalogStore, { plugins, reapply });
    return Array.from(plugins);
};

const isResourceObject = (candidate: ResourceIncomingValue | null | undefined): candidate is ResourceIncomingObject => isObject(candidate);

const isValidModelItemForRuntime = (candidate: ResourceIncomingValue | null | undefined): boolean => {
    if (!isResourceObject(candidate)) return false;
    const id = candidate['universalId'] || candidate['id'] || candidate['name'];
    return Boolean(id && (getModelPlugin(candidate) || candidate['type'] === 'virtual'));
};

export { isValidModelItemForRuntime, loadModelsPluginsForRuntime, renderModelsItemsForRuntime };
