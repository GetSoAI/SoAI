/* SoAI - Chat configuration presets tab markup [frontend/assets/ts/features/chat/modals/markup/chatconfigurationmodal/tabs/presets.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderPresetLibraryTab } from '@core/presets/library/markup.ts';
import { uiAttr, uiHtml } from '@core/security/uiHtml.ts';
import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { CHAT_CONFIGURATION_MODAL_ID } from '@features/chat/modals/constants.ts';

const buildPresetsTabMarkup = (): string => {
    const resetLabel = i18n.t('settings.system.resetButtonLabel');
    return renderPresetLibraryTab({
        modalId: CHAT_CONFIGURATION_MODAL_ID,
        newPresetAction: CHAT_ACTIONS.NEW_PRESET,
        contentClassName: 'chat-configuration-presets-content',
        utility: uiHtml`
    <div class="configuration-library-utility glass-surface-medium">
      <div>
        <strong data-modal-localize="text">${i18n.t('chat.configuration.presetLibrary.restoreTitle')}</strong>
        <p data-modal-localize="text">${i18n.t('chat.configuration.presetLibrary.restoreHint')}</p>
      </div>
      <button type="button" class="ui-button ui-variant-danger" data-action="${uiAttr(CHAT_ACTIONS.RESTORE_PARAMETER_DEFAULTS)}" aria-label="${uiAttr(resetLabel)}" data-tooltip="${uiAttr(resetLabel)}" data-modal-localize="text aria-label data-tooltip">${resetLabel}</button>
    </div>`
    }).html;
};

export { buildPresetsTabMarkup };
