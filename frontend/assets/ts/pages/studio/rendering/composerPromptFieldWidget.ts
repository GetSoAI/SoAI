/* SoAI - Studio composer prompt field [frontend/assets/ts/pages/studio/rendering/composerPromptFieldWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { STUDIO_PROMPT_MAX_CHARS } from '@core/api/contracts/studioContracts.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { iconSlot, select, selectOptions } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { estimateTokens, selectedModel, selectedOperation } from '@pages/studio/state/selectorsDomain.ts';

const PROMPT_COUNTER_THRESHOLD = 0.9;
const TOKEN_GUIDANCE_THRESHOLD = 0.8;

interface StudioTranslationChoices {
    readonly models: readonly { id: string; label: string }[];
}

const promptSemantics = (state: StudioSessionState): string => selectedOperation(state)?.promptSemantics ?? (state.mode === 'edit' ? 'instruction' : 'result_description');

const promptPlaceholder = (state: StudioSessionState): string => (promptSemantics(state) === 'instruction' ? i18n.t('studio.prompt.placeholderEdit') : i18n.t('studio.prompt.placeholderCreate'));

const renderTranslateGroup = (state: StudioSessionState, translation: StudioTranslationChoices): TrustedHtml => {
    const options = translation.models.map((model) => ({ value: model.id, label: model.label, selected: model.id === state.draft.translateModel }));
    return uiHtml`<div class="studio-subfield" data-presence data-presence-atomic><label for="studio-translate-model">${i18n.t('studio.translate.modelLabel')}</label>${select('studio-translate-model', selectOptions(options))}<div class="form-help">${i18n.t('studio.translate.help')}</div></div>`;
};

const renderTranslateToggle = (state: StudioSessionState, translation: StudioTranslationChoices): TrustedHtml => (translation.models.length > 0 || state.draft.translate ? uiHtml`<label class="toggle-switch studio-translate-toggle" data-tooltip="${uiAttr(i18n.t('studio.translate.tooltip'))}"><input type="checkbox" id="studio-translate" ${uiAttributes({ checked: state.draft.translate })}><span class="slider"></span><span class="toggle-label">${i18n.t('studio.translate.label')}</span></label>` : EMPTY_UI_HTML);

const renderTranslateDisclosure = (state: StudioSessionState, translation: StudioTranslationChoices): TrustedHtml => (translation.models.length > 0 && state.draft.translate ? renderTranslateGroup(state, translation) : EMPTY_UI_HTML);

const renderPromptField = (state: StudioSessionState, translation: StudioTranslationChoices): TrustedHtml => {
    const toggle = renderTranslateToggle(state, translation);
    const group = renderTranslateDisclosure(state, translation);
    return uiHtml`<div class="form-group" data-field="prompt">
        <div class="studio-field-label-row"><label for="studio-prompt">${i18n.t('studio.prompt.label')}</label><span class="form-help studio-prompt-counter" data-studio-ref="prompt-counter" aria-live="off"></span></div>
        <div class="studio-prompt-field">
            <textarea id="studio-prompt" class="studio-prompt-input" dir="auto" rows="3" maxlength="${String(STUDIO_PROMPT_MAX_CHARS)}" placeholder="${uiAttr(promptPlaceholder(state))}" aria-describedby="studio-prompt-help"></textarea>
            <div class="studio-prompt-actions">${toggle}<button type="button" class="goto-prompts-btn ui-icon-button chat-input-action-inline" data-action="${STUDIO_ACTIONS.savedPrompts}" ${renderLabelAttributes(i18n.t('studio.prompt.savedPrompts'))}>${iconSlot('prompt')}</button></div>
        </div>
        <div class="studio-disclosure-host" data-studio-ref="translate-host">${group}</div>
        <div class="form-help" id="studio-prompt-help" data-studio-ref="prompt-help" data-presence hidden></div>
    </div>`;
};

const promptCounterText = (state: StudioSessionState): string => {
    const length = state.draft.prompt.length;
    return length > STUDIO_PROMPT_MAX_CHARS * PROMPT_COUNTER_THRESHOLD ? `${i18n.formatNumber(length)} / ${i18n.formatNumber(STUDIO_PROMPT_MAX_CHARS)}` : '';
};

const promptTokenHelp = (state: StudioSessionState): string => {
    const budget = selectedOperation(state)?.positiveTokens ?? null;
    const model = selectedModel(state);
    if (budget === null || model === null) return '';
    const tokens = estimateTokens(state.draft.prompt);
    if (tokens <= budget * TOKEN_GUIDANCE_THRESHOLD) return '';
    return tokens > budget ? i18n.t('studio.prompt.tokensOver', { tokens, budget, model: model.display.title }) : i18n.t('studio.prompt.tokensNear', { tokens, budget });
};

export { promptCounterText, promptPlaceholder, promptTokenHelp, renderPromptField, renderTranslateDisclosure, renderTranslateGroup, renderTranslateToggle };
export type { StudioTranslationChoices };
