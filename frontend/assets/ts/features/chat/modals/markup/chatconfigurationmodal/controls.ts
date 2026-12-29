/* SoAI - Chat feature controls [frontend/assets/ts/features/chat/modals/markup/chatconfigurationmodal/controls.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { ConfigurationToggleLabels } from '@core/forms/configurationFieldMarkup.ts';

const resolveEnabledDisabledToggleLabels = (): ConfigurationToggleLabels => ({
    trueLabel: i18n.t('chat.parameters.enabled'),
    falseLabel: i18n.t('chat.parameters.disabled')
});

export { resolveEnabledDisabledToggleLabels };
