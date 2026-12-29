/* SoAI - Chat feature storage events [frontend/assets/ts/features/chat/storage/events.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { applyConversationTitleMetadata } from '@features/chat/conversation/conversationPersistenceSnapshots.ts';
import type { WebuiConversationResponse } from '@core/api/contracts/webuiConversationContracts.ts';
import { APIError } from '@core/apiError.ts';
import { WEBSOCKET_EVENT_CONTRACTS } from '@core/realtime/eventcontracts/registry.ts';
import type { ConversationCreatedEvent, ConversationDeletedEvent, ConversationUpdatedEvent } from '@core/realtime/eventcontracts/conversationContracts.ts';
import { createWebSocketContractBinding, subscribeManagedWebSocketContracts } from '@core/realtime/websocketBatchSubscription.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { captureConversationListInsertGuard, invalidateConversationListRefresh, isConversationListReadingSnapshot, refreshConversationList } from '@features/chat/storage/conversationListRefresh.ts';
import { parseBackendConversationRecord, parseBackendConversationUpdateEvent } from '@features/chat/storage/conversationPayloadParsing.ts';
import type { ChatStorageManagerContract } from '@features/chat/storage/managerContracts.ts';
import type { Conversation } from '@features/chat/storage/storageModels.ts';
import { i18n } from '@core/i18n/index.ts';
import { isPageTerminating } from '@core/lifecycle/pageTermination.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { handleMessageSaved } from '@features/chat/storage/messageSavedEvents.ts';

type ChatStorageEventsRuntime = Pick<ChatStorageManagerContract, 'api' | 'chatStreamService' | 'clearConversationSelection' | 'consumeMatchingLocalMessageWrite' | 'conversationManager' | 'errorHandler' | 'evictConversationMessages' | 'handleConversationDeleted' | 'handleConversationSettingsAuthorityChanged' | 'invalidateChatMarkup' | 'isActive' | 'loadConversationMessages' | 'refreshConversationListUI' | 'refreshConversationMetadataUI' | 'refreshConversationsUI' | 'showNotification' | 'state' | 'stopStreaming'>;

type ConversationCreationReads = Map<string, AbortController>;

const CONVERSATION_CREATED_FAILURE = 'Failed to handle conversation created event';

const shouldIgnoreConversationEventFailure = <T>(manager: ChatStorageEventsRuntime, error: T): boolean => {
    return !manager.isActive() || (isPageTerminating() && isAbortError(error));
};

const reportEventRefreshFailure = async <T>(manager: ChatStorageEventsRuntime, message: string, errorValue: T): Promise<void> => {
    if (shouldIgnoreConversationEventFailure(manager, errorValue)) {
        return;
    }
    const error = ensureError(errorValue);
    manager.errorHandler?.warn?.('ChatStorageManager', message, error);
    manager.showNotification(i18n.t('chat.errors.syncFailed'), 'error');
    await refreshConversationList(manager).catch((refreshError) => {
        if (shouldIgnoreConversationEventFailure(manager, refreshError)) {
            return;
        }
        const runtimeError = ensureError(refreshError);
        manager.errorHandler?.warn?.('ChatStorageManager', 'Failed to refresh conversations after a realtime sync error', runtimeError);
    });
};

const runConversationEventHandler = (manager: ChatStorageEventsRuntime, message: string, operation: () => Promise<void>): void => {
    void operation().catch((error) => reportEventRefreshFailure(manager, message, error));
};

const markConversationPersisted = (manager: ChatStorageEventsRuntime, conversationId: string): void => {
    manager.conversationManager.markConversationPersisted(conversationId);
};

const applyConversationUpdatedEventPayload = (manager: ChatStorageEventsRuntime, event: ConversationUpdatedEvent): boolean => {
    const existingConversationId = event.convId;
    const currentConversation = manager.state.getConversations().get(existingConversationId);
    const parsed = parseBackendConversationUpdateEvent(event, currentConversation ? currentConversation.modelSettings : { model: null });
    if (!currentConversation) {
        return parsed.patch.settingsAuthorityChanged === true;
    }
    const conversationId = parsed.conversationId;
    const targetConversation = manager.state.getConversations().get(conversationId);
    if (!targetConversation) {
        return parsed.patch.settingsAuthorityChanged === true;
    }
    const updatedAt = parsed.patch.updatedAt;
    const isStalePatch = updatedAt < targetConversation.updatedAt;
    applyConversationTitleMetadata(targetConversation, parsed.patch);
    if (isStalePatch) return parsed.patch.settingsAuthorityChanged === true;
    if (parsed.patch.isFavorite !== undefined) {
        targetConversation.isFavorite = parsed.patch.isFavorite;
    }
    if (parsed.patch.color !== undefined) {
        targetConversation.color = parsed.patch.color;
    }
    if (parsed.patch.modelSettings !== undefined) {
        targetConversation.modelSettings = parsed.patch.modelSettings;
    }
    if (parsed.patch.isArchived !== undefined) {
        targetConversation.isArchived = parsed.patch.isArchived;
    }
    if (parsed.patch.messageCount !== undefined) {
        targetConversation.messageCount = parsed.patch.messageCount;
    }
    targetConversation.updatedAt = Math.max(targetConversation.updatedAt, updatedAt);
    return parsed.patch.settingsAuthorityChanged === true;
};

const shouldRemoveArchivedConversationFromList = (manager: ChatStorageEventsRuntime, event: ConversationUpdatedEvent, conversationId: string, conversation: Conversation | undefined): boolean => {
    if (manager.state.getCurrentConversationId() === conversationId) {
        return false;
    }
    if (event.isArchived !== true) {
        return false;
    }
    return conversation?.isArchived === true;
};

const cancelConversationCreationRead = (reads: ConversationCreationReads, conversationId: string): void => {
    reads.get(conversationId)?.abort();
    reads.delete(conversationId);
};

const runConversationCreationRead = async (reads: ConversationCreationReads, conversationId: string, operation: (signal: AbortSignal) => Promise<void>): Promise<void> => {
    reads.get(conversationId)?.abort();
    const read = new AbortController();
    reads.set(conversationId, read);
    try {
        await operation(read.signal);
    } finally {
        if (reads.get(conversationId) === read) reads.delete(conversationId);
    }
};

const reconcileCreatedConversation = async (manager: ChatStorageEventsRuntime, event: ConversationCreatedEvent, signal: AbortSignal): Promise<void> => {
    const conversationId = event.convId;
    const canInsertIntoCatalog = captureConversationListInsertGuard(manager);
    let response: WebuiConversationResponse;
    try {
        response = await manager.api.webui.chat.get(conversationId, { signal });
    } catch (error) {
        if (signal.aborted || (error instanceof APIError && error.status === 404)) return;
        throw error;
    }
    if (signal.aborted || !manager.isActive() || manager.conversationManager.isConversationCreationPending(conversationId)) return;
    const conversations = manager.state.getConversations();
    if (conversations.has(conversationId)) return;
    const conversation = parseBackendConversationRecord(response);
    if (conversation.id !== conversationId || conversation.updatedAt < event.lastModifiedAtMs) throw new Error('Conversation detail does not match the creation event');
    if (conversation.isArchived === true) return;
    if (!canInsertIntoCatalog()) {
        await refreshConversationList(manager);
        return;
    }
    conversations.set(conversationId, conversation);
    await manager.refreshConversationListUI();
};

const handleConversationCreated = async (manager: ChatStorageEventsRuntime, event: ConversationCreatedEvent, reads: ConversationCreationReads): Promise<void> => {
    if (!manager.isActive()) return;
    const conversationId = event.convId;
    markConversationPersisted(manager, conversationId);
    if (reads.has(conversationId) || manager.state.getConversations().has(conversationId) || manager.conversationManager.isConversationCreationPending(conversationId)) {
        return;
    }
    await runConversationCreationRead(reads, conversationId, async (signal) => {
        try {
            await reconcileCreatedConversation(manager, event, signal);
        } catch (error) {
            if (signal.aborted || shouldIgnoreConversationEventFailure(manager, error)) return;
            await reportEventRefreshFailure(manager, CONVERSATION_CREATED_FAILURE, ensureError(error));
        }
    });
};

const handleConversationUpdated = async (manager: ChatStorageEventsRuntime, event: ConversationUpdatedEvent, reads: ConversationCreationReads): Promise<void> => {
    if (!manager.isActive()) {
        return;
    }
    const conversationId = event.convId;
    const wasInMap = manager.state.getConversations().has(conversationId);
    const creationReadPending = !wasInMap && reads.has(conversationId);
    const updateOverlapsCatalogRead = !wasInMap && isConversationListReadingSnapshot(manager);
    markConversationPersisted(manager, conversationId);
    const settingsAuthorityChanged = applyConversationUpdatedEventPayload(manager, event);
    if (!manager.isActive()) {
        return;
    }
    if (settingsAuthorityChanged || creationReadPending || updateOverlapsCatalogRead) {
        if (creationReadPending) await runConversationCreationRead(reads, conversationId, () => refreshConversationList(manager));
        else await refreshConversationList(manager);
        if (!manager.isActive()) {
            return;
        }
        if (settingsAuthorityChanged) manager.handleConversationSettingsAuthorityChanged(conversationId);
        return;
    }
    const updatedConversation = manager.state.getConversations().get(conversationId);
    if (shouldRemoveArchivedConversationFromList(manager, event, conversationId, updatedConversation)) {
        invalidateConversationListRefresh(manager);
        manager.state.getConversations().delete(conversationId);
        manager.invalidateChatMarkup('list');
        await manager.refreshConversationListUI();
        return;
    }
    if (!wasInMap && event.isArchived === false) {
        await refreshConversationList(manager);
        return;
    }
    await manager.refreshConversationMetadataUI();
};

const handleConversationDeleted = async (manager: ChatStorageEventsRuntime, event: ConversationDeletedEvent, reads: ConversationCreationReads): Promise<void> => {
    if (!manager.isActive()) {
        return;
    }
    const conversationId = event.convId;
    cancelConversationCreationRead(reads, conversationId);
    invalidateConversationListRefresh(manager);
    const currentConversationId = manager.state.getCurrentConversationId();
    const shouldStopStreaming = currentConversationId === conversationId || manager.chatStreamService.isStreaming(conversationId);
    if (shouldStopStreaming) {
        manager.stopStreaming('Conversation deleted');
    }
    await manager.handleConversationDeleted(conversationId);
};

const subscribeToConversationEvents = (manager: ChatStorageEventsRuntime, resources: ResourceTracker): void => {
    const reads: ConversationCreationReads = new Map();
    const cancelCreationReads = (): void => {
        for (const conversationId of reads.keys()) cancelConversationCreationRead(reads, conversationId);
    };
    let catalogRecoveryPending = false;
    try {
        resources.track(cancelCreationReads);
        resources.track(
            subscribeManagedWebSocketContracts({
                label: 'ChatStorageManager',
                events: [
                    createWebSocketContractBinding({
                        contract: WEBSOCKET_EVENT_CONTRACTS.conversation.created,
                        handler: (event) => runConversationEventHandler(manager, CONVERSATION_CREATED_FAILURE, () => handleConversationCreated(manager, event, reads))
                    }),
                    createWebSocketContractBinding({
                        contract: WEBSOCKET_EVENT_CONTRACTS.conversation.updated,
                        handler: (event) => runConversationEventHandler(manager, 'Failed to handle conversation updated event', () => handleConversationUpdated(manager, event, reads))
                    }),
                    createWebSocketContractBinding({
                        contract: WEBSOCKET_EVENT_CONTRACTS.conversation.deleted,
                        handler: (event) => runConversationEventHandler(manager, 'Failed to handle conversation deleted event', () => handleConversationDeleted(manager, event, reads))
                    }),
                    createWebSocketContractBinding({
                        contract: WEBSOCKET_EVENT_CONTRACTS.conversation.messageSaved,
                        handler: (event) =>
                            runConversationEventHandler(manager, 'Failed to handle message saved event', () => {
                                if (reads.has(event.convId) && !manager.state.getConversations().has(event.convId)) {
                                    return runConversationCreationRead(reads, event.convId, () => handleMessageSaved(manager, event));
                                }
                                return handleMessageSaved(manager, event);
                            })
                    }),
                    createWebSocketContractBinding({
                        contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.disconnected,
                        handler: (event) => {
                            catalogRecoveryPending = event.sessionClosure !== 'invalidate';
                            cancelCreationReads();
                            invalidateConversationListRefresh(manager);
                        }
                    }),
                    createWebSocketContractBinding({
                        contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.connected,
                        handler: () => {
                            if (!catalogRecoveryPending) return;
                            catalogRecoveryPending = false;
                            runConversationEventHandler(manager, 'Failed to reconcile conversations after reconnecting', () => refreshConversationList(manager));
                        }
                    })
                ]
            })
        );
    } catch (error) {
        resources.cleanup();
        throw error;
    }
};

export { subscribeToConversationEvents };
