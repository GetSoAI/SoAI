/* SoAI - OpenAI capability dependency resolution and draft reconciliation [frontend/assets/ts/features/models/capabilities/openaiCapabilityResolution.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { hasImageOperation } from '@core/api/contracts/imageModelContracts.ts';
import { i18n } from '@core/i18n/index.ts';
import { hasOpenAIModality, isOpenAICapabilityEnabled, normalizeOpenAICapabilityToken } from '@core/openai/capabilityChecks.ts';
import { isString } from '@core/typeGuards.ts';
import { isJsonArray, isJsonObject, type JsonObject } from '@core/types/jsonValues.ts';
import type { ModelRecord } from '@core/types/modelTypes.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import { resolveOpenAICapabilityRequirement, type OpenAICapabilityRequirement } from '@features/models/capabilities/openaiCapabilityDependencies.ts';
import { isSafeOpenAICapabilityToken, resolveOpenAICapabilityOverrideMode, setOpenAICapabilityOverrideMode, type OpenAICapabilityOverrideCategory, type OpenAICapabilityOverrideMode, type OpenAICapabilityOverrideState } from '@features/models/capabilities/openaiCapabilityState.ts';

interface OpenAICapabilityResolutionInput {
    model: ModelRecord;
    plugin: PluginRecord | null;
    manifest: JsonObject | null;
    state: OpenAICapabilityOverrideState;
}

interface OpenAICapabilityRowState {
    mode: OpenAICapabilityOverrideMode;
    autoSupported: boolean;
    lockedReason: string | null;
    blockedByImageMaster: boolean;
}

const extractManifestTokens = (manifest: JsonObject, category: OpenAICapabilityOverrideCategory): string[] => {
    const raw = manifest[category];
    if (!isJsonArray(raw)) {
        return [];
    }
    return raw.map((entry): string => (isString(entry) ? normalizeOpenAICapabilityToken(entry) : '')).filter((token: string): boolean => Boolean(token) && isSafeOpenAICapabilityToken(token));
};

const extractPluginModalities = (plugin: PluginRecord | null): string[] => {
    if (!plugin || !Array.isArray(plugin.modalities)) {
        return [];
    }
    const normalized: string[] = [];
    for (const entry of plugin['modalities']) {
        if (!isString(entry)) {
            continue;
        }
        const token = normalizeOpenAICapabilityToken(entry);
        if (token && isSafeOpenAICapabilityToken(token)) {
            normalized.push(token);
        }
    }
    return Array.from(new Set(normalized));
};

const extractModelModalities = (model: ModelRecord): string[] => {
    if (!Array.isArray(model.modalities)) {
        return ['text'];
    }
    const normalized = model.modalities.map((entry): string => (isString(entry) ? normalizeOpenAICapabilityToken(entry) : '')).filter((token: string): boolean => Boolean(token) && isSafeOpenAICapabilityToken(token));
    return normalized.includes('text') ? normalized : ['text', ...normalized];
};

const getPluginOpenAIRecord = (plugin: PluginRecord | null): JsonObject | null => {
    const pluginOpenAI = plugin?.capabilities?.openai;
    return isJsonObject(pluginOpenAI) ? pluginOpenAI : null;
};

const resolveVisibleModalities = (input: OpenAICapabilityResolutionInput, manifest: JsonObject): string[] => {
    const manifestModalities = extractManifestTokens(manifest, 'modalities');
    const pluginModalities = extractPluginModalities(input.plugin);
    const modelModalities = extractModelModalities(input.model);
    const baseModalities = pluginModalities.length ? pluginModalities : modelModalities;
    return manifestModalities.length ? manifestModalities.filter((token) => token === 'text' || baseModalities.includes(token) || resolveOpenAICapabilityOverrideMode(input.state.original, 'modalities', token) !== 'auto') : baseModalities;
};

const isCapabilityAdvertisedByModel = (model: ModelRecord, category: OpenAICapabilityOverrideCategory, token: string): boolean => {
    if (category === 'modalities') {
        return hasOpenAIModality(model.openaiBaseProfile?.['modalities'], token);
    }
    const modelOpenAI = model.openaiBaseProfile?.['openai_capabilities'];
    return isOpenAICapabilityEnabled(isJsonObject(modelOpenAI) ? modelOpenAI : null, category, token);
};

const isCapabilitySupportedByModel = (input: OpenAICapabilityResolutionInput, category: OpenAICapabilityOverrideCategory, token: string): boolean => {
    const linkedModality = token === 'vision' ? 'vision' : token === 'input_audio' ? 'audio' : null;
    const linkedFeature = token === 'vision' ? 'vision' : token === 'audio' ? 'input_audio' : null;
    if ((category === 'chat_features' && linkedModality !== null && resolveOpenAICapabilityOverrideMode(input.state.current, 'modalities', linkedModality) === 'enabled') || (category === 'modalities' && linkedFeature !== null && resolveOpenAICapabilityOverrideMode(input.state.current, 'chat_features', linkedFeature) === 'enabled')) {
        return true;
    }
    return isCapabilityAdvertisedByModel(input.model, category, token);
};

const isCapabilityEffective = (input: OpenAICapabilityResolutionInput, category: OpenAICapabilityOverrideCategory, token: string): boolean => {
    if (category === 'modalities' && token === 'text') {
        return true;
    }
    if (category === 'modalities') {
        const pluginModalities = extractPluginModalities(input.plugin);
        if (pluginModalities.length && !pluginModalities.includes(token)) return false;
    } else if (!isOpenAICapabilityEnabled(getPluginOpenAIRecord(input.plugin), category, token)) {
        return false;
    }
    const mode = resolveOpenAICapabilityOverrideMode(input.state.current, category, token);
    return mode === 'enabled' || (mode === 'auto' && isCapabilitySupportedByModel(input, category, token));
};

const resolveEffectiveModalities = (input: OpenAICapabilityResolutionInput, manifest: JsonObject): ReadonlySet<string> => {
    const visibleModalities = resolveVisibleModalities(input, manifest);
    const effective = new Set<string>();
    for (const token of visibleModalities) {
        if (isCapabilityEffective(input, 'modalities', token)) {
            effective.add(token);
        }
    }
    effective.add('text');
    return effective;
};

const isCapabilityRequirementMet = (input: OpenAICapabilityResolutionInput, requirement: OpenAICapabilityRequirement, effectiveModalities: ReadonlySet<string>): boolean => {
    if (requirement.category === 'modalities') {
        return effectiveModalities.has(requirement.token);
    }
    return isCapabilityEffective(input, requirement.category, requirement.token);
};

const resolveCapabilityRowState = (input: OpenAICapabilityResolutionInput, category: OpenAICapabilityOverrideCategory, token: string, effectiveModalities: ReadonlySet<string>): OpenAICapabilityRowState => {
    const mode = resolveOpenAICapabilityOverrideMode(input.state.current, category, token);
    const baseSupported = isCapabilitySupportedByModel(input, category, token);
    if (category === 'modalities' && token === 'text') {
        return { mode, autoSupported: true, lockedReason: i18n.t('modelDetail.cards.capabilities.lockedReasons.text'), blockedByImageMaster: false };
    }
    const requirement = resolveOpenAICapabilityRequirement(category, token, hasImageOperation(input.model.imageSupport, 'image_edit'));
    const requirementMet = requirement === null || isCapabilityRequirementMet(input, requirement, effectiveModalities);
    const requirementAvailable = requirement === null || (requirement.category === 'modalities' ? extractPluginModalities(input.plugin).includes(requirement.token) : isOpenAICapabilityEnabled(getPluginOpenAIRecord(input.plugin), requirement.category, requirement.token));
    const imageMasterDisabled = hasImageOperation(input.model.imageSupport, 'image_edit') && category === 'image_features' && resolveOpenAICapabilityOverrideMode(input.state.current, 'endpoints', 'images') === 'disabled';
    return { mode, autoSupported: baseSupported && requirementMet && !imageMasterDisabled, lockedReason: imageMasterDisabled ? i18n.t('modelDetail.cards.capabilities.lockedReasons.requiresImages') : requirement && !requirementAvailable ? requirement.reason : null, blockedByImageMaster: imageMasterDisabled };
};

const reconcileOpenAICapabilityDraft = (input: OpenAICapabilityResolutionInput): void => {
    const { state, manifest } = input;
    if (!manifest) throw new Error('OpenAI capability editing requires its manifest');
    const originalInput = { ...input, state: { ...state, current: state.original } };
    const originalModalities = resolveEffectiveModalities(originalInput, manifest);
    let removed: boolean;
    do {
        removed = false;
        for (const [category, modes] of state.current) {
            for (const [token, mode] of modes) {
                if (resolveOpenAICapabilityOverrideMode(state.original, category, token) !== 'auto') continue;
                const originalRow = resolveCapabilityRowState(originalInput, category, token, originalModalities);
                if ((mode === 'enabled') !== originalRow.autoSupported) continue;
                const candidate = { ...state };
                setOpenAICapabilityOverrideMode(candidate, category, token, 'auto');
                const candidateInput = { ...input, state: candidate };
                const candidateRow = resolveCapabilityRowState(candidateInput, category, token, resolveEffectiveModalities(candidateInput, manifest));
                if (candidateRow.autoSupported !== originalRow.autoSupported) continue;
                state.current = candidate.current;
                removed = true;
            }
        }
    } while (removed);
};

export { extractManifestTokens, extractPluginModalities, getPluginOpenAIRecord, isCapabilityAdvertisedByModel, reconcileOpenAICapabilityDraft, resolveCapabilityRowState, resolveEffectiveModalities, resolveVisibleModalities };
export type { OpenAICapabilityResolutionInput, OpenAICapabilityRowState };
