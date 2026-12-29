/* SoAI - Chat storage message window loading [frontend/assets/ts/features/chat/storage/messageWindowLoading.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { serializeConversationMessageWindowRequest } from '@core/api/contracts/webuiConversationRequestContracts.ts';
import { isAbortError, runWithAbortSignalScope, throwIfAborted } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { comparePersistedMessageCursors } from '@features/chat/message/persistedMessageIdentity.ts';
import { requireConversationId } from '@features/chat/validation/ids.ts';
import { ConversationSnapshotChangedError, readSnapshotWindow, requireStableSnapshotWindow } from '@features/chat/storage/conversationSnapshotLoading.ts';
import { parseMessageWindowResponse, parseRunningActivitySnapshot, type MessageWindowResponse } from '@features/chat/storage/messageWindowPersistence.ts';
import { computeRunningActivitySnapshot } from '@features/chat/storage/runningActivitySnapshotComputation.ts';
import { applyWindowToConversation, resolveKnownPersistedMessageCount, resolveRetainedTailBackfill, type RetainedTailBackfill } from '@features/chat/storage/messageWindowState.ts';
import type { ChatStorageManagerContract } from '@features/chat/storage/managerContracts.ts';
import type { ChatStorageMessageRecord, Conversation, LoadConversationMessagesOptions, MessageWindowDirection } from '@features/chat/storage/storageModels.ts';

type ChatMessageWindowRuntime = Pick<ChatStorageManagerContract, 'api' | 'chatStreamService' | 'errorHandler' | 'isActive' | 'messageWindowRequests' | 'runWithBoundary' | 'state' | 'validateStoredMessageTimestamps'>;

const normalizeExpectedMessageCount = (value: number | undefined): number | null => {
    return typeof value === 'number' && Number.isFinite(value) && Number.isInteger(value) && value >= 0 ? value : null;
};

const isWindowResponseApplicable = (conversation: Conversation, expectedMessageCount: number | null, readTotalCount: number, readLastModifiedAtMs: number, force: boolean, allowAuthoritativeCountDecrease: boolean): boolean => {
    if (conversation.history !== undefined && readLastModifiedAtMs < conversation.history.version) {
        return false;
    }
    if (readLastModifiedAtMs < conversation.updatedAt) {
        return false;
    }
    if (force || allowAuthoritativeCountDecrease) {
        return true;
    }
    if (expectedMessageCount === null) {
        return true;
    }
    if (resolveKnownPersistedMessageCount(conversation) > expectedMessageCount) {
        return false;
    }
    return readTotalCount >= expectedMessageCount;
};

const loadRunningActivitySnapshot = async (manager: ChatMessageWindowRuntime, conversationId: string, signal?: AbortSignal): Promise<void> => {
    const controller = manager.messageWindowRequests.resolveRunningActivityController(conversationId);
    await controller.runLatest(async (request) => {
        const response = await runWithAbortSignalScope([request.signal, signal], async (combinedSignal) => {
            return await manager.runWithBoundary('chat:refreshRunningActivitySnapshot', async () => {
                return await manager.api.webui.chat.messages.runningActivity(conversationId, { signal: combinedSignal });
            });
        });
        throwIfAborted(signal);
        const currentConversationId = manager.state.getCurrentConversationId();
        if (!request.isCurrent() || !manager.isActive() || currentConversationId !== conversationId) {
            return null;
        }
        const parsed = parseRunningActivitySnapshot(response);
        if (parsed.convId !== conversationId) {
            throw new Error('Running activity snapshot conversation id does not match the request');
        }
        const conversation = manager.state.getConversations().get(conversationId);
        if (!conversation?.history) {
            return null;
        }
        conversation.history.runningActivity = computeRunningActivitySnapshot(parsed);
        return null;
    });
};

const refreshRunningActivitySnapshotForHydratedWindow = async (manager: ChatMessageWindowRuntime, conversationId: string, signal?: AbortSignal): Promise<void> => {
    try {
        await loadRunningActivitySnapshot(manager, conversationId, signal);
    } catch (error) {
        if (isAbortError(error)) {
            return;
        }
        manager.errorHandler?.warn?.('ChatStorageMessageWindowLoading', 'Running activity snapshot refresh failed', ensureError(error));
    }
};

const isRetainedTailBackfillComplete = (messageWindow: MessageWindowResponse, backfill: RetainedTailBackfill, backfilledCount: number): boolean => {
    if (!messageWindow.hasOlder || messageWindow.oldestCursor === null || backfilledCount >= backfill.retainedOlderCount) {
        return true;
    }
    return comparePersistedMessageCursors(messageWindow.oldestCursor, backfill.coverageCursor) <= 0;
};

const readRetainedTailBackfill = async (manager: ChatMessageWindowRuntime, conversationId: string, tailWindow: MessageWindowResponse, backfill: RetainedTailBackfill, signal: AbortSignal): Promise<MessageWindowResponse> => {
    let olderMessages: ChatStorageMessageRecord[] = [];
    let oldestWindow = tailWindow;
    try {
        while (!isRetainedTailBackfillComplete(oldestWindow, backfill, olderMessages.length)) {
            const olderWindow = await readSnapshotWindow(manager, conversationId, oldestWindow.oldestCursor, backfill.retainedOlderCount - olderMessages.length, signal);
            requireStableSnapshotWindow(tailWindow, olderWindow, oldestWindow.oldestCursor);
            olderMessages = [...olderWindow.messages, ...olderMessages];
            oldestWindow = olderWindow;
        }
    } catch (error) {
        const backfillError = ensureError(error);
        if (isAbortError(backfillError)) {
            throw backfillError;
        }
        if (!(backfillError instanceof ConversationSnapshotChangedError)) {
            manager.errorHandler?.warn?.('ChatStorageMessageWindowLoading', 'Retained message history backfill failed; applying the tail window only', backfillError);
        }
        return tailWindow;
    }
    const messages = [...olderMessages, ...tailWindow.messages];
    return {
        ...tailWindow,
        messages,
        returnedCount: messages.length,
        loadedCountHint: tailWindow.loadedCountHint + olderMessages.length,
        oldestCursor: oldestWindow.oldestCursor,
        hasOlder: oldestWindow.hasOlder
    };
};

const loadWindowResponse = async (manager: ChatMessageWindowRuntime, conversationId: string, options: LoadConversationMessagesOptions, direction: MessageWindowDirection): Promise<void> => {
    const controller = manager.messageWindowRequests.resolveWindowController(conversationId, direction);
    await controller.runLatest(async (request) => {
        const response = await runWithAbortSignalScope([request.signal, options.signal], async (signal) => {
            return await manager.runWithBoundary('chat:loadConversationMessages', async () => {
                return await manager.api.webui.chat.messages.window(conversationId, serializeConversationMessageWindowRequest(options), { signal });
            });
        });
        throwIfAborted(options.signal);
        const isReadCurrent = (): boolean => request.isCurrent() && manager.isActive() && manager.state.getCurrentConversationId() === conversationId;
        if (!isReadCurrent()) {
            return null;
        }
        const requestedWindow = parseMessageWindowResponse(response);
        if (requestedWindow.convId !== conversationId) {
            throw new Error('Message window response conversation id does not match the request');
        }
        const expectedMessageCount = normalizeExpectedMessageCount(options.expectedMessageCount);
        const resolveApplicableConversation = (messageWindow: MessageWindowResponse): Conversation | null => {
            const candidate = isReadCurrent() ? manager.state.getConversations().get(conversationId) : undefined;
            if (candidate === undefined || (options.isCurrentOperation !== undefined && !options.isCurrentOperation())) {
                return null;
            }
            return isWindowResponseApplicable(candidate, expectedMessageCount, messageWindow.totalCount, messageWindow.lastModifiedAtMs, options.force === true, options.allowAuthoritativeCountDecrease === true) ? candidate : null;
        };
        const readConversation = resolveApplicableConversation(requestedWindow);
        if (readConversation === null) {
            return null;
        }
        const replaceLocalAssistantTail = direction === 'tail' && options.allowAuthoritativeCountDecrease === true;
        const backfill = direction === 'tail' ? resolveRetainedTailBackfill(readConversation, requestedWindow, replaceLocalAssistantTail) : null;
        const readResult = backfill === null ? requestedWindow : await runWithAbortSignalScope([request.signal, options.signal], async (signal) => await readRetainedTailBackfill(manager, conversationId, requestedWindow, backfill, signal));
        throwIfAborted(options.signal);
        const conversation = backfill === null ? readConversation : resolveApplicableConversation(readResult);
        if (conversation === null) {
            return null;
        }
        const previousWindow = options.onApplied ? { ...conversation } : null;
        applyWindowToConversation(manager, conversation, readResult, direction, options.mergeStreamingAssistants !== false, replaceLocalAssistantTail);
        manager.validateStoredMessageTimestamps();
        if (conversation.history !== undefined && previousWindow !== null) options.onApplied?.(conversation.history, previousWindow);
        return null;
    });
};

async function loadConversationMessages(manager: ChatMessageWindowRuntime, conversationId: string, options: LoadConversationMessagesOptions = {}): Promise<void> {
    if (options.signal?.aborted) return;
    if (options.isCurrentOperation !== undefined && !options.isCurrentOperation()) {
        return;
    }
    const normalizedConversationId = requireConversationId(conversationId, 'Conversation');
    const conversation = manager.state.getConversations().get(normalizedConversationId);
    if (!conversation) {
        throw new Error(`Conversation not found: ${normalizedConversationId}`);
    }
    const direction = options.direction ?? 'tail';
    try {
        if (direction === 'tail' || direction === 'around') {
            manager.messageWindowRequests.invalidateConversation(normalizedConversationId);
            await loadWindowResponse(manager, normalizedConversationId, options, direction);
            if (options.isCurrentOperation !== undefined && !options.isCurrentOperation()) return;
            if (conversation.history?.totalCount === 0) return;
            await refreshRunningActivitySnapshotForHydratedWindow(manager, normalizedConversationId, options.signal);
            return;
        }
        await loadWindowResponse(manager, normalizedConversationId, options, direction);
    } catch (error) {
        if (isAbortError(error)) {
            return;
        }
        throw error;
    }
}

const refreshRunningActivitySnapshot = async (manager: ChatMessageWindowRuntime, conversationId: string): Promise<void> => {
    const normalizedConversationId = requireConversationId(conversationId, 'Conversation');
    try {
        await loadRunningActivitySnapshot(manager, normalizedConversationId);
    } catch (error) {
        if (isAbortError(error)) {
            return;
        }
        throw error;
    }
};

export { loadConversationMessages, refreshRunningActivitySnapshot };
