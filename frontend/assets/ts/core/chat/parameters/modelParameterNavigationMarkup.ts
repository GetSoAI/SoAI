/* SoAI - Model parameter navigation markup [frontend/assets/ts/core/chat/parameters/modelParameterNavigationMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { dom } from '@core/dom/dom.ts';
import { toTrimmedString } from '@core/normalize.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttr, uiHtml, uiText } from '@core/security/uiHtml.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { windowIdentity } from '@core/runtime/windowIdentity.ts';

const CHAT_PARAMETER_ACTION_OPEN_MODEL_SETTINGS = 'chat-parameters:open-model-settings';

const renderModelParameterNavigationMarkup = (action: string, { isDetached = windowIdentity.isDetachedContext(), showUnavailableHint = true }: { isDetached?: boolean; showUnavailableHint?: boolean } = {}): TrustedHtml => {
    if (isDetached) return EMPTY_UI_HTML;
    const title = i18n.t('chat.configuration.model_settings.title');
    const buttonLabel = i18n.t('settings.title');
    const buttonTitle = i18n.t('header.actions.openSettings');
    const unavailable = showUnavailableHint ? uiHtml`<span class="configuration-hint" data-model-detail-unavailable data-modal-localize="text">${uiText(i18n.t('chat.configuration.model_settings.detailUnavailable'))}</span>` : EMPTY_UI_HTML;
    return uiHtml`
        <div class="configuration-section-header">
            <div class="chat-configuration-section-title" data-modal-localize="text">${uiText(title)}</div>
            <button type="button" class="ui-button model-settings-link" data-action="${uiAttr(action)}" aria-label="${uiAttr(buttonTitle)}" data-tooltip="${uiAttr(buttonTitle)}" disabled aria-disabled="true" data-modal-localize="text aria-label data-tooltip">${uiText(buttonLabel)}</button>
        </div>
        ${unavailable}
    `;
};

const configureModelParameterNavigation = (modal: Element, detailUniversalId: string | null, action: string = CHAT_PARAMETER_ACTION_OPEN_MODEL_SETTINGS): string | null => {
    if (windowIdentity.isDetachedContext()) return null;
    const button = dom.resolve(`[data-action="${action}"]`, modal);
    const unavailable = dom.resolve('[data-model-detail-unavailable]', modal);
    if (!(button instanceof HTMLButtonElement)) throw new Error('Model parameter navigation button is missing');
    if (action === CHAT_PARAMETER_ACTION_OPEN_MODEL_SETTINGS && !(unavailable instanceof HTMLElement)) throw new Error('Model parameter navigation status is missing');
    const normalized = toTrimmedString(detailUniversalId);
    setControlDisabledState(button, !normalized);
    unavailable?.classList.toggle('u-hidden', Boolean(normalized));
    return normalized || null;
};

export { CHAT_PARAMETER_ACTION_OPEN_MODEL_SETTINGS, configureModelParameterNavigation, renderModelParameterNavigationMarkup };
