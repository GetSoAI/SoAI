/* SoAI - Public Chat input failure messages [frontend/assets/ts/features/chat/conversationinputs/conversationInputFailurePresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ConversationInputFailure } from '@core/api/contracts/chatQueueDraftContracts.ts';
import { i18n } from '@core/i18n/index.ts';

const formatConversationInputFailure = (failure: ConversationInputFailure): string => {
    const parameters = { id: failure.inputId };
    if (failure.state === 'effect_unknown') return i18n.t('chat.inputQueue.effectUnknown', parameters);
    const message = failure.materializedMessageId === undefined ? i18n.t('chat.inputQueue.failed', parameters) : failure.materializedMessageId === null ? i18n.t('chat.inputQueue.failedBeforeSave', parameters) : i18n.t('chat.inputQueue.responseFailed', parameters);
    return failure.rejectedParameter ? `${message} ${i18n.t('chat.stream.errors.providerParameter', { 'param': failure.rejectedParameter })}` : message;
};

export { formatConversationInputFailure };
