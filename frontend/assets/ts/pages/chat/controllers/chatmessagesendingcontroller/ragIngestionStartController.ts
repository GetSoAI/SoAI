/* SoAI - Chat message sending RAG ingestion start controller [frontend/assets/ts/pages/chat/controllers/chatmessagesendingcontroller/ragIngestionStartController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireChatRagIngestionService } from '@core/chat/ragIngestionServiceAccess.ts';
import { raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';
import type { Conversation } from '@features/chat/public.ts';
import type { MessageSendingHost, StartRagIngestionArguments } from '@pages/chat/controllers/chatmessagesendingcontroller/types.ts';

const startRagIngestionForMessageSending = async (host: MessageSendingHost, inputArguments: StartRagIngestionArguments, signal: AbortSignal): Promise<void> => {
    throwIfAborted(signal);
    const conversation: Conversation = {
        ...inputArguments.conversation,
        messageCount: inputArguments.conversation.history?.totalCount ?? inputArguments.conversation.messageCount ?? inputArguments.conversation.messages.length
    };
    await raceWithAbortSignal(host.services.getConversationManager().ensureConversationPersisted(conversation), signal);
    throwIfAborted(signal);
    await requireChatRagIngestionService().start({
        conversationId: inputArguments.conversationId,
        files: inputArguments.files,
        attachmentSource: inputArguments.attachmentSource
    });
};

export { startRagIngestionForMessageSending };
