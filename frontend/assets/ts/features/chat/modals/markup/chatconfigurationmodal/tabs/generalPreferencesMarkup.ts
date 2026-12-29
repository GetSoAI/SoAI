/* SoAI - Chat feature general preferences markup [frontend/assets/ts/features/chat/modals/markup/chatconfigurationmodal/tabs/generalPreferencesMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderConfigurationToggle, type ConfigurationToggleLabels } from '@core/forms/configurationFieldMarkup.ts';
import type { ChatPageMarkupContext } from '@features/chat/modals/markup/chatPageMarkupContext.ts';

const buildGeneralPreferencesMarkup = (inputArguments: { modalId: string; strings: ChatPageMarkupContext['strings']; uiIdAttr: (token: string) => string; enabledDisabledLabels: ConfigurationToggleLabels }): string => {
    const { modalId, strings, uiIdAttr, enabledDisabledLabels } = inputArguments;
    return `
  <div class="form-group setting-change-surface">
    <label for="${uiIdAttr('conversation-pdf-export-toggle')}" data-modal-localize="text">${strings.exportToPdf}</label>
    ${renderConfigurationToggle({
        modalId,
        token: 'conversation-pdf-export-toggle',
        inputClassName: 'conversation-pdf-export-toggle',
        checked: false,
        labels: enabledDisabledLabels,
        dataParameter: 'conversation_pdf_export_enabled'
    })}
    <span class="configuration-hint" data-modal-localize="text">${strings.exportToPdfHint}</span>
  </div>

  <div class="form-group setting-change-surface">
    <label for="${uiIdAttr('inherit-last-settings-toggle')}" data-modal-localize="text">${strings.newConversationInheritLastSettings}</label>
    ${renderConfigurationToggle({
        modalId,
        token: 'inherit-last-settings-toggle',
        inputClassName: 'inherit-last-settings-toggle',
        checked: true,
        labels: enabledDisabledLabels,
        dataParameter: 'new_conversation_inherit_last_settings'
    })}
    <span class="configuration-hint" data-modal-localize="text">${strings.newConversationInheritLastSettingsHint}</span>
  </div>

  <div class="form-group setting-change-surface">
    <label for="${uiIdAttr('ctrl-enter-send-toggle')}" data-modal-localize="text">${strings.ctrlEnterSend}</label>
    ${renderConfigurationToggle({
        modalId,
        token: 'ctrl-enter-send-toggle',
        inputClassName: 'ctrl-enter-send-toggle',
        checked: false,
        labels: enabledDisabledLabels,
        dataParameter: 'ctrl_enter_send_enabled'
    })}
    <span class="configuration-hint" data-modal-localize="text">${strings.ctrlEnterSendHint}</span>
  </div>

  <div class="form-group setting-change-surface">
    <label for="${uiIdAttr('show-people-toggle')}" data-modal-localize="text">${strings.showPeople}</label>
    ${renderConfigurationToggle({
        modalId,
        token: 'show-people-toggle',
        inputClassName: 'show-people-toggle',
        checked: true,
        labels: enabledDisabledLabels,
        dataParameter: 'show_people'
    })}
    <span class="configuration-hint" data-modal-localize="text">${strings.showPeopleHint}</span>
  </div>
`;
};

export { buildGeneralPreferencesMarkup };
