/* SoAI - Studio composer model field [frontend/assets/ts/pages/studio/rendering/composerModelFieldWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { StudioOperation } from '@core/api/contracts/studioContracts.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiHtml } from '@core/security/uiHtml.ts';
import type { StudioCatalogModel, StudioModelDisplay, StudioUnavailableEntry } from '@pages/studio/contracts/catalogDomain.ts';
import type { StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { formGroup, optionGroup, select, selectOptions, type StudioSelectOption } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { catalogModels, draftModelId, modelById, modelsFor, operationFor, selectedModel, unavailableModelsFor } from '@pages/studio/state/selectorsDomain.ts';

const operationLabel = (operation: StudioOperation): string => (operation === 'image_edit' ? i18n.t('studio.mode.edit') : operation === 'image_upscale' ? i18n.t('studio.mode.upscale') : i18n.t('studio.mode.create'));

const capabilityLabel = (model: StudioCatalogModel): string =>
    Object.keys(model.operations)
        .map((operation) => (operation === 'image_edit' || operation === 'image_upscale' || operation === 'image_generation' ? operationLabel(operation) : ''))
        .filter((label) => label !== '')
        .join(', ');

const exclusionLabel = (reason: string | undefined): string => {
    switch (reason) {
        case 'image_operation_unsupported':
            return i18n.t('studio.exclusion.unsupported');
        case 'image_backend_unavailable':
            return i18n.t('studio.exclusion.backendUnavailable');
        case 'image_contract_invalid':
            return i18n.t('studio.exclusion.notQualified');
        case 'image_contract_changed':
            return i18n.t('studio.exclusion.requalify');
        case 'image_model_not_local':
            return i18n.t('studio.exclusion.notDownloaded');
        case 'image_parameter_invalid':
            return i18n.t('studio.exclusion.invalidSettings');
        case 'image_quantization_gpu':
            return i18n.t('studio.exclusion.quantizationGpu');
        case 'image_quantization_memory':
            return i18n.t('studio.exclusion.quantizationMemory');
        case 'image_quantization_hardware_unavailable':
            return i18n.t('studio.exclusion.quantizationHardware');
        case 'image_quantization_select_gpu':
            return i18n.t('studio.exclusion.quantizationSelectGpu');
        case 'image_quantization_dependency':
            return i18n.t('studio.exclusion.quantizationDependency');
        default:
            return i18n.t('studio.exclusion.unavailable');
    }
};

const unavailableModelText = (entry: StudioUnavailableEntry, operation: StudioOperation, title = entry.display.title): string => `${title} · ${exclusionLabel(entry.operations[operation]?.[0]?.reason)}`;

const cannotLabel = (operation: StudioOperation): string => (operation === 'image_edit' ? i18n.t('studio.model.cannotEditGroup') : operation === 'image_upscale' ? i18n.t('studio.model.cannotUpscaleGroup') : i18n.t('studio.model.cannotCreateGroup'));

const modelOptions = (state: StudioSessionState, operation: StudioOperation): { body: TrustedHtml; empty: boolean } => {
    const current = draftModelId(state);
    const eligible = modelsFor(state, operation).filter((entry) => entry.type === 'model');
    const pools = modelsFor(state, operation).filter((entry) => entry.type === 'pool');
    const ineligible = operation === 'image_upscale' ? [] : catalogModels(state).filter((entry) => entry.operations[operation] === undefined && Object.keys(entry.operations).some((key) => key !== 'image_upscale'));
    const unavailable = (state.catalog?.unavailable ?? []).filter((entry) => entry.operations[operation] !== undefined);
    const titleCounts = new Map<string, number>();
    for (const { display } of [...eligible, ...ineligible, ...unavailable]) {
        titleCounts.set(display.title, (titleCounts.get(display.title) ?? 0) + 1);
    }
    const modelLabel = ({ title, quantizationSource }: StudioModelDisplay): string => (quantizationSource !== undefined && (titleCounts.get(title) ?? 0) > 1 ? `${title} · ${quantizationSource}` : title);
    const empty = eligible.length === 0 && pools.length === 0;
    const leading: StudioSelectOption[] = [];
    if (empty) leading.push({ value: '', label: unavailableModelsFor(state, operation).length > 0 ? i18n.t('studio.blocking.noModel') : operation === 'image_upscale' ? i18n.t('studio.model.noUpscaler') : i18n.t('studio.model.noModel'), selected: true, disabled: true });
    else if (selectedModel(state) === null) leading.push({ value: '', label: operation === 'image_upscale' ? i18n.t('studio.model.chooseUpscaler') : i18n.t('studio.model.choose'), selected: true, disabled: true });
    const blocked = [...ineligible.map((entry) => ({ value: entry.id, label: i18n.t('studio.model.onlyCapability', { model: modelLabel(entry.display), capabilities: capabilityLabel(entry) }), selected: entry.id === current, disabled: entry.id !== current })), ...unavailable.map((entry) => ({ value: entry.id, label: unavailableModelText(entry, operation, modelLabel(entry.display)), selected: false, disabled: true }))];
    const body = joinUiHtml([
        selectOptions(leading),
        optionGroup(
            i18n.t('studio.model.modelsGroup'),
            eligible.map((entry) => ({ value: entry.id, label: modelLabel(entry.display), selected: entry.id === current }))
        ),
        optionGroup(
            i18n.t('studio.model.poolsGroup'),
            pools.map((entry) => ({ value: entry.id, label: i18n.plural('studio.model.poolOption', entry.operations[operation]?.candidates.length ?? 0, { model: entry.display.title }), selected: entry.id === current }))
        ),
        optionGroup(cannotLabel(operation), blocked)
    ]);
    return { body, empty };
};

const renderModelFacts = (state: StudioSessionState, model: StudioCatalogModel): TrustedHtml => {
    const operation = model.operations[operationFor(state.mode)];
    const facts: string[] = [];
    if (state.mode === 'upscale' && model.builtIn) {
        facts.push(i18n.t('studio.upscaler.builtInFacts'));
    } else {
        if (model.type === 'pool') facts.push(operation ? i18n.t('studio.model.poolPicks', { models: operation.candidates.map((id) => modelById(state, id)?.display.title ?? id).join(' · ') }) : model.display.subtitle);
        else if (model.display.subtitle !== '') facts.push(model.display.subtitle);
        if (model.display.quantizationSource !== undefined) facts.push(model.display.quantizationSource);
        if (operation) facts.push(operation.maskMode === 'forbidden' ? capabilityLabel(model) : i18n.t('studio.model.withMasks', { capabilities: capabilityLabel(model) }));
    }
    const warning = operation?.defaultError ? uiHtml`<div class="form-disclaimer form-disclaimer-warning studio-inline-notice" data-presence data-presence-atomic>${state.access.manage ? i18n.t('studio.model.invalidSettingsManage') : i18n.t('studio.model.invalidSettingsAsk')}</div>` : EMPTY_UI_HTML;
    return uiHtml`<div class="studio-model-facts"><span class="studio-model-fact studio-model-fact--meta u-truncate">${facts.join(' · ')}</span></div>${warning}`;
};

const modelError = (state: StudioSessionState, operation: StudioOperation): string => {
    const model = selectedModel(state);
    if (model === null || model.operations[operation] !== undefined) return '';
    const alternatives = modelsFor(state, operation)
        .map((entry) => entry.display.title)
        .join(' · ');
    if (alternatives === '') return '';
    return operation === 'image_edit' ? i18n.t('studio.model.cannotEdit', { model: model.display.title, alternatives }) : i18n.t('studio.model.cannotCreate', { model: model.display.title, alternatives });
};

const renderModelField = (state: StudioSessionState): TrustedHtml => {
    const operation = operationFor(state.mode);
    const model = selectedModel(state);
    const { body, empty } = modelOptions(state, operation);
    const facts = model === null ? EMPTY_UI_HTML : renderModelFacts(state, model);
    return formGroup('model', { label: i18n.t('studio.model.label'), labelFor: 'studio-model', body: uiHtml`${select('studio-model', body, empty, 'studio-model-error')}<div class="studio-model-facts-host" data-studio-ref="model-facts">${facts}</div>`, error: modelError(state, operation) });
};

export { operationLabel, renderModelField, unavailableModelText };
