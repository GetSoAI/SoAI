/* SoAI - Chat feature configuration general tab [frontend/assets/ts/features/chat/modals/markup/chatconfigurationmodal/tabs/chatConfigurationGeneralTab.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { modalUiId } from '@core/modals/uiIds.ts';
import { uiAttr } from '@core/security/uiHtml.ts';
import { CHAT_CONFIGURATION_MODAL_ID } from '@features/chat/modals/constants.ts';
import type { ChatPageMarkupContext } from '@features/chat/modals/markup/chatPageMarkupContext.ts';
import { renderConfigurationToggle } from '@core/forms/configurationFieldMarkup.ts';
import { resolveEnabledDisabledToggleLabels } from '@features/chat/modals/markup/chatconfigurationmodal/controls.ts';
import { buildGeneralIdentityMarkup } from '@features/chat/modals/markup/chatconfigurationmodal/tabs/generalIdentityMarkup.ts';
import { buildGeneralPreferencesMarkup } from '@features/chat/modals/markup/chatconfigurationmodal/tabs/generalPreferencesMarkup.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderAgentModeOptions } from '@features/chat/agent/agentModeLabels.ts';

const buildGeneralTabMarkup = (context: ChatPageMarkupContext): string => {
    const { strings } = context;
    const modalId = CHAT_CONFIGURATION_MODAL_ID;

    const uiIdAttr = (token: string): string => uiAttr(modalUiId(modalId, token)).html;
    const enabledDisabledLabels = resolveEnabledDisabledToggleLabels();

    return `
<div id="${uiIdAttr('general-content')}" class="tab-content is-active chat-config-general-tab">
  <div class="configuration-grid ui-modal-grid">
    <div class="form-group setting-change-surface chat-config-general-primary">
      <div class="configuration-field-header">
        <span id="${uiIdAttr('configuration-model-label')}" class="form-label" data-modal-localize="text">${i18n.html(context.sanitizer, 'chat.configuration.configurationModel.label')}</span>
        <div class="chat-config-field-hide-model">
          <label for="${uiIdAttr('hide-real-model-checkbox')}" data-modal-localize="text">${strings.hideRealModel}</label>
          ${renderConfigurationToggle({
              modalId,
              token: 'hide-real-model-checkbox',
              inputClassName: 'hide-real-model-checkbox',
              checked: false,
              labels: enabledDisabledLabels,
              inline: true,
              dataParameter: 'hide_real_model'
          })}
        </div>
      </div>
      <div class="model-selector page-header-filter-select" data-chat-model-control="true" data-scope="configuration" aria-labelledby="${uiIdAttr('configuration-model-label')}"></div>
    </div>
    <div class="form-group setting-change-surface chat-config-general-primary">
      <div class="configuration-field-header">
        <label id="${uiIdAttr('agent-mode-label')}" for="${uiIdAttr('agent-mode-select')}" data-modal-localize="text">${i18n.html(context.sanitizer, 'chat.empty.modeLabel')}</label>
      </div>
      <div class="chat-config-mode-field">
        <select id="${uiIdAttr('agent-mode-select')}" class="form-input chat-config-mode-control chat-agent-mode-control" data-setting="agent.mode" data-agent-mode="chat" data-modal-localize="options" hidden>
          ${renderAgentModeOptions(context.sanitizer, 'chat')}
        </select>
        <span id="${uiIdAttr('managed-agent-mode')}" class="chat-config-mode-control chat-agent-mode-control" data-agent-mode="chat" hidden></span>
      </div>
    </div>
${buildGeneralIdentityMarkup({ strings, uiIdAttr })}
${buildGeneralPreferencesMarkup({ modalId, strings, uiIdAttr, enabledDisabledLabels })}
</div>
</div>
`;
};

export { buildGeneralTabMarkup };
