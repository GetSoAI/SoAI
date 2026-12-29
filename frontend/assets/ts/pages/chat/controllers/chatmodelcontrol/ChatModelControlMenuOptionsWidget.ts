/* SoAI - Chat model control menu option grouping and search indexing [frontend/assets/ts/pages/chat/controllers/chatmodelcontrol/ChatModelControlMenuOptionsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createSearchTextIndex, matchesSearchFilterQuery } from '@core/search/searchQuery.ts';
import { getCurrentLocale } from '@core/languageservice/service.ts';
import { resolveModelIdentityMatch, resolveModelSelectionId } from '@core/models/modelIdentity.ts';
import { isChatCapableModel, isChatSelectableModel, isModelEnabled } from '@core/models/chatModelAvailability.ts';
import type { ModelData } from '@core/types/modelTypes.ts';
import { groupChatModelsByProvider, resolveChatModelStatusSuffix } from '@pages/chat/controllers/chatmodelscontroller/ChatModelMenuOptionGroupingWidget.ts';

type ChatModelMenuOptionStatus = 'loaded' | 'available' | 'unavailable';

type ChatModelMenuOption = {
    id: string;
    name: string;
    label: string;
    status: ChatModelMenuOptionStatus;
    searchIndex: string;
    disabled: boolean;
    selected: boolean;
};

type ChatModelMenuOptionGroup = {
    key: string;
    label: string;
    options: ChatModelMenuOption[];
};

const resolveOptionStatus = (model: ModelData): ChatModelMenuOptionStatus => {
    if (!isChatSelectableModel(model)) return 'unavailable';
    return model.loaded ? 'loaded' : 'available';
};

const createModelSearchIndex = (model: ModelData, providerLabel: string): string => createSearchTextIndex([model.id, model.name, model.universalId, model.modelId, model.sourceModelId, model.rawUpstreamModelId, model.alias, model.displayName, model.plugin, model.pluginName, model.provider, model.providerId, model.providerName, providerLabel].filter((value): value is string => typeof value === 'string'));

const createModelOption = (model: ModelData, selectedModelId: string | null, providerLabel: string): ChatModelMenuOption => {
    const id = resolveModelSelectionId(model);
    const status = resolveOptionStatus(model);
    return {
        id,
        name: model.name,
        label: `${model.name} ${resolveChatModelStatusSuffix(model)}`.trim(),
        status,
        searchIndex: createModelSearchIndex(model, providerLabel),
        disabled: status === 'unavailable',
        selected: selectedModelId !== null && id === selectedModelId
    };
};

const isChatModelMenuEntryVisible = (searchIndex: string, query: string): boolean => matchesSearchFilterQuery(searchIndex, query);

const buildChatModelMenuOptionGroups = (inputArguments: { models: ModelData[]; selectedModelId: string | null }): ChatModelMenuOptionGroup[] => {
    const listedIds = new Set<string>();
    const chatModels = inputArguments.models.filter((model) => {
        if (!isModelEnabled(model) || !isChatCapableModel(model)) return false;
        const id = resolveModelSelectionId(model);
        if (listedIds.has(id)) return false;
        listedIds.add(id);
        return true;
    });
    const selectedModel = inputArguments.selectedModelId === null ? null : resolveModelIdentityMatch(inputArguments.models, inputArguments.selectedModelId);
    const selectedModelId = selectedModel ? resolveModelSelectionId(selectedModel) : null;
    const providers = Array.from(groupChatModelsByProvider(chatModels), ([key, provider]) => ({ key, ...provider }));
    if (providers.length <= 1) {
        const provider = providers[0];
        return provider ? [{ key: provider.key, label: '', options: provider.models.map((model) => createModelOption(model, selectedModelId, provider.label)) }] : [];
    }
    const locale = getCurrentLocale();
    return providers.map((provider) => ({ key: provider.key, label: provider.label, options: provider.models.map((model) => createModelOption(model, selectedModelId, provider.label)) })).sort((left, right) => left.label.localeCompare(right.label, locale));
};

export { buildChatModelMenuOptionGroups, isChatModelMenuEntryVisible };
export type { ChatModelMenuOption, ChatModelMenuOptionGroup, ChatModelMenuOptionStatus };
