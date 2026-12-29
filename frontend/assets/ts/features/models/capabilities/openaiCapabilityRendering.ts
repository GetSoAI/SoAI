/* SoAI - Models feature OpenAI capability rendering [frontend/assets/ts/features/models/capabilities/openaiCapabilityRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveOpenAICapabilityRequirement } from '@features/models/capabilities/openaiCapabilityDependencies.ts';
import { extractManifestTokens, extractPluginModalities, getPluginOpenAIRecord, isCapabilityAdvertisedByModel, resolveCapabilityRowState, resolveEffectiveModalities, resolveVisibleModalities, type OpenAICapabilityResolutionInput, type OpenAICapabilityRowState } from '@features/models/capabilities/openaiCapabilityResolution.ts';
import { renderToggleSwitch } from '@core/toggleSwitch.ts';
import { hasImageOperation } from '@core/api/contracts/imageModelContracts.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatRelativeTime } from '@core/primitives/dateTime.ts';
import { isOpenAICapabilityEnabled } from '@core/openai/capabilityChecks.ts';
import { escapeAttribute, escapeHtml } from '@core/security/textSanitizer.ts';
import { isJsonObject } from '@core/types/jsonValues.ts';
import type { ModelRecord } from '@core/types/modelTypes.ts';
import { OPENAI_CAPABILITY_OVERRIDE_CATEGORIES, isSafeOpenAICapabilityToken, resolveOpenAICapabilityOverrideMode, type OpenAICapabilityOverrideCategory, type OpenAICapabilityOverrideMode } from '@features/models/capabilities/openaiCapabilityState.ts';
import { EDIT_MODEL_MODAL_ACTION_TOGGLE_OPENAI_CAPABILITY } from '@features/models/modals/constants.ts';

interface OpenAICapabilityRenderingHost {
    resolveOpenAICapabilityLabel(category: OpenAICapabilityOverrideCategory, token: string): string;
}

interface OpenAICapabilityRenderInput extends OpenAICapabilityResolutionInput {
    host: OpenAICapabilityRenderingHost;
}

const resolveSectionLabel = (category: OpenAICapabilityOverrideCategory): string => {
    switch (category) {
        case 'endpoints':
            return i18n.t('modelDetail.cards.capabilities.sections.endpoints');
        case 'responses_features':
            return i18n.t('modelDetail.cards.capabilities.sections.responsesFeatures');
        case 'image_features':
            return i18n.t('modelDetail.cards.capabilities.sections.imageFeatures');
        case 'chat_features':
            return i18n.t('modelDetail.cards.capabilities.sections.chatFeatures');
        case 'modalities':
            return i18n.t('modelDetail.cards.capabilities.sections.modalities');
    }
};

const isCapabilityUnverified = (model: ModelRecord, category: OpenAICapabilityOverrideCategory, token: string): boolean => {
    const evidence = model.openaiCapabilityEvidence?.[category];
    const entry = isJsonObject(evidence) ? evidence[token] : null;
    return isJsonObject(entry) && entry['status'] === 'unknown';
};

const resolveModeLabel = (mode: OpenAICapabilityOverrideMode, autoSupported: boolean): string => {
    switch (mode) {
        case 'auto':
            return autoSupported ? i18n.t('modelDetail.cards.capabilities.modes.autoOn') : i18n.t('modelDetail.cards.capabilities.modes.autoOff');
        case 'enabled':
            return i18n.t('modelDetail.cards.capabilities.modes.enabled');
        case 'disabled':
            return i18n.t('modelDetail.cards.capabilities.modes.disabled');
    }
};

const renderCapabilityRow = (input: OpenAICapabilityRenderInput, category: OpenAICapabilityOverrideCategory, token: string, row: OpenAICapabilityRowState): string => {
    if (!isSafeOpenAICapabilityToken(token) || !isSafeOpenAICapabilityToken(category)) {
        return '';
    }
    const { mode, autoSupported, lockedReason, blockedByImageMaster } = row;
    const dirty = mode !== resolveOpenAICapabilityOverrideMode(input.state.original, category, token);
    const declaredImageEdit = hasImageOperation(input.model.imageSupport, 'image_edit');
    const requirement = resolveOpenAICapabilityRequirement(category, token, declaredImageEdit);
    const advertised = isCapabilityAdvertisedByModel(input.model, category, token);
    const reason = category === 'modalities' && token === 'text' ? lockedReason : [!advertised && !isCapabilityUnverified(input.model, category, token) ? i18n.t('modelDetail.cards.capabilities.lockedReasons.unsupported') : null, requirement ? requirement.reason : null].filter(Boolean).join(' ');
    const reasonHtml = reason ? `<div class="openai-capability-reason">${escapeHtml(reason)}</div>` : '';
    const unverifiedHtml = isCapabilityUnverified(input.model, category, token) ? `<span class="openai-capability-evidence" data-tooltip="${escapeAttribute(i18n.t('modelDetail.cards.capabilities.unverifiedHint'))}">${escapeHtml(i18n.t('modelDetail.cards.capabilities.unverified'))}</span>` : '';
    const label = input.host.resolveOpenAICapabilityLabel(category, token);
    const toggle = renderToggleSwitch({
        id: `openai-capability-${category}-${token}`,
        checked: !blockedByImageMaster && (mode === 'enabled' || (mode === 'auto' && autoSupported)),
        disabled: Boolean(lockedReason),
        labels: { trueLabel: i18n.t('modelDetail.cards.capabilities.modes.enabled'), falseLabel: i18n.t('modelDetail.cards.capabilities.modes.disabled') },
        showLabel: false,
        ariaLabel: label,
        title: resolveModeLabel(mode, autoSupported),
        wrapperClassName: 'openai-capability-mode',
        wrapperDataset: { action: EDIT_MODEL_MODAL_ACTION_TOGGLE_OPENAI_CAPABILITY, category, token, mode, autoSupported: String(autoSupported), toggleLocked: String(Boolean(lockedReason)), declaredImageEdit: String(declaredImageEdit) }
    });
    return `<div class="openai-capability-row setting-change-surface${dirty ? ' modified' : ''}${mode !== 'auto' ? ' is-overridden' : ''}${lockedReason ? ' is-locked' : ''}">
        <div class="openai-capability-meta">
            <div class="openai-capability-label">
                <span class="openai-capability-name">${escapeHtml(label)}</span>
                ${unverifiedHtml}
            </div>
            ${reasonHtml}
        </div>
        ${toggle}
    </div>`;
};

const renderInspectionStatus = (model: ModelRecord): string => {
    const inspection = model.capabilityInspection;
    if (!inspection || (inspection['outcome'] !== 'degraded' && inspection['outcome'] !== 'pending')) return '';
    const code = inspection['failure_code'];
    const message = inspection['outcome'] === 'pending' ? i18n.t('modelDetail.cards.capabilities.unverified') : code === 'input_changed' ? i18n.t('modelDetail.cards.capabilities.inspectionChanged') : code === 'metadata_invalid' ? i18n.t('modelDetail.cards.capabilities.inspectionInvalid') : i18n.t('modelDetail.cards.capabilities.inspectionUnavailable');
    const observed = inspection['observed_at_ms'];
    const age = typeof observed === 'number' && observed > 0 && Number.isFinite(new Date(observed).getTime()) ? i18n.t('modelDetail.cards.capabilities.inspectionObserved', { time: formatRelativeTime(observed, Date.now()) }) : '';
    return `<div class="openai-capabilities-message" role="status">${escapeHtml([message, age].filter(Boolean).join(' '))}</div>`;
};

const renderOpenAICapabilityOverrides = (input: OpenAICapabilityRenderInput): string => {
    const inspectionStatus = renderInspectionStatus(input.model);
    if (!input.manifest || !input.model.openaiBaseProfile) {
        return inspectionStatus || `<div class="openai-capabilities-message">${escapeHtml(i18n.t('modelDetail.cards.capabilities.manifestLoading'))}</div>`;
    }
    const pluginOpenAIRecord = getPluginOpenAIRecord(input.plugin);
    const pluginModalities = extractPluginModalities(input.plugin);
    if (!pluginOpenAIRecord && pluginModalities.length === 0) {
        return inspectionStatus || `<div class="openai-capabilities-message">${escapeHtml(i18n.t('modelDetail.cards.capabilities.pluginCapabilitiesUnavailable'))}</div>`;
    }
    const effectiveModalities = resolveEffectiveModalities(input, input.manifest);
    const sections: string[] = [];
    for (const category of OPENAI_CAPABILITY_OVERRIDE_CATEGORIES) {
        const rows: string[] = [];
        const tokens = category === 'modalities' ? resolveVisibleModalities(input, input.manifest) : extractManifestTokens(input.manifest, category);
        for (const token of tokens) {
            if (category !== 'modalities') {
                if (!pluginOpenAIRecord || !isOpenAICapabilityEnabled(pluginOpenAIRecord, category, token)) {
                    continue;
                }
            }
            rows.push(renderCapabilityRow(input, category, token, resolveCapabilityRowState(input, category, token, effectiveModalities)));
        }
        const renderedRows = rows.filter(Boolean).join('');
        if (renderedRows) {
            sections.push(`<div class="openai-capabilities-category" data-category="${escapeAttribute(category)}"><div class="openai-capabilities-category-title">${escapeHtml(resolveSectionLabel(category))}</div></div>`);
            sections.push(`<div class="openai-capabilities-category-rows">${renderedRows}</div>`);
        }
    }
    return sections.length ? `<div class="openai-capabilities-overrides">${inspectionStatus}${sections.join('')}</div>` : inspectionStatus || `<div class="openai-capabilities-message">${escapeHtml(i18n.t('modelDetail.cards.capabilities.none'))}</div>`;
};

export { renderOpenAICapabilityOverrides };
