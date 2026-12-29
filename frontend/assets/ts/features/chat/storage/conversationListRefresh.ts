/* SoAI - Chat feature conversation list refresh [frontend/assets/ts/features/chat/storage/conversationListRefresh.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { applyConversationSnapshotTitleMetadata } from '@features/chat/conversation/conversationPersistenceSnapshots.ts';
import { isArray, isBoolean, isNumber } from '@core/typeGuards.ts';
import { serverEpochMs } from '@core/time/clock.ts';
import { parseBackendConversationList } from '@features/chat/storage/conversationPayloadParsing.ts';
import type { Conversation } from '@features/chat/storage/storageModels.ts';
import type { ChatStorageManagerContract } from '@features/chat/storage/managerContracts.ts';
import type { WebuiConversationResponse } from '@core/api/contracts/webuiConversationContracts.ts';
import { resolveKnownPersistedMessageCount } from '@features/chat/storage/messageWindowState.ts';

type ChatConversationListRuntime = Pick<ChatStorageManagerContract, 'api' | 'clearConversationSelection' | 'conversationManager' | 'isActive' | 'refreshConversationListUI' | 'state'>;

interface ConversationListRefreshState {
    sequence: number;
    readingSnapshot: boolean;
}

const conversationListRefreshStateByManager = new WeakMap<ChatConversationListRuntime, ConversationListRefreshState>();

const resolveConversationListRefreshState = (manager: ChatConversationListRuntime): ConversationListRefreshState => {
    const existing = conversationListRefreshStateByManager.get(manager);
    if (existing) {
        return existing;
    }
    const state = { sequence: 0, readingSnapshot: false };
    conversationListRefreshStateByManager.set(manager, state);
    return state;
};

const invalidateConversationListRefresh = (manager: ChatConversationListRuntime): number => {
    const state = resolveConversationListRefreshState(manager);
    state.sequence += 1;
    state.readingSnapshot = false;
    return state.sequence;
};

const captureConversationListInsertGuard = (manager: ChatConversationListRuntime): (() => boolean) => {
    const state = resolveConversationListRefreshState(manager);
    const sequence = state.sequence;
    return () => state.sequence === sequence && !state.readingSnapshot;
};

const isConversationListReadingSnapshot = (manager: ChatConversationListRuntime): boolean => conversationListRefreshStateByManager.get(manager)?.readingSnapshot === true;

const wasConversationModifiedAfterRefreshStart = (conversation: Conversation, refreshStartedAtMs: number): boolean => {
    if (!isNumber(refreshStartedAtMs) || !Number.isFinite(refreshStartedAtMs) || refreshStartedAtMs <= 0) {
        throw new Error('Conversation list refresh requires a positive refresh start timestamp');
    }
    const createdAt = conversation.createdAt;
    const updatedAt = conversation.updatedAt;
    if (isNumber(createdAt) && Number.isFinite(createdAt) && createdAt >= refreshStartedAtMs) {
        return true;
    }
    if (isNumber(updatedAt) && Number.isFinite(updatedAt) && updatedAt >= refreshStartedAtMs) {
        return true;
    }
    return false;
};

const copyOptionalBooleanField = (target: Conversation, source: Conversation, field: 'isAutomation' | 'isMessaging' | 'isArchived'): void => {
    const value = source[field];
    if (isBoolean(value)) {
        target[field] = value;
        return;
    }
    delete target[field];
};

const mergeExistingConversationRefreshState = (normalizedConversation: Conversation, existingConversation: Conversation, preserveSelectedWindow: boolean): void => {
    const incomingUpdatedAt = normalizedConversation.updatedAt;
    const titleTarget = { ...existingConversation };
    applyConversationSnapshotTitleMetadata(titleTarget, normalizedConversation);
    normalizedConversation.title = titleTarget.title;
    if (titleTarget.titleAutoUpdateAllowed !== undefined) normalizedConversation.titleAutoUpdateAllowed = titleTarget.titleAutoUpdateAllowed;
    else delete normalizedConversation.titleAutoUpdateAllowed;
    if (titleTarget.committedTitleMetadata) normalizedConversation.committedTitleMetadata = titleTarget.committedTitleMetadata;
    else delete normalizedConversation.committedTitleMetadata;
    const invalidatesHydratedHistory = incomingUpdatedAt >= existingConversation.updatedAt && normalizedConversation.messageCount !== undefined && normalizedConversation.messageCount < resolveKnownPersistedMessageCount(existingConversation);
    if (incomingUpdatedAt < existingConversation.updatedAt) {
        normalizedConversation.color = existingConversation.color;
        normalizedConversation.isFavorite = existingConversation.isFavorite;
        normalizedConversation.modelSettings = existingConversation.modelSettings;
        normalizedConversation.messageCount = existingConversation.messageCount ?? existingConversation.messages.length;
        copyOptionalBooleanField(normalizedConversation, existingConversation, 'isAutomation');
        copyOptionalBooleanField(normalizedConversation, existingConversation, 'isMessaging');
        normalizedConversation.messagingPlatform = existingConversation.messagingPlatform ?? null;
        normalizedConversation.messagingAccountLabel = existingConversation.messagingAccountLabel ?? null;
        normalizedConversation.messagingAccountSnapshotId = existingConversation.messagingAccountSnapshotId ?? null;
        if (existingConversation.settingsAuthority) normalizedConversation.settingsAuthority = existingConversation.settingsAuthority;
        else delete normalizedConversation.settingsAuthority;
        copyOptionalBooleanField(normalizedConversation, existingConversation, 'isArchived');
    }
    normalizedConversation.updatedAt = Math.max(existingConversation.updatedAt, incomingUpdatedAt);
    normalizedConversation.messagesHydrated = preserveSelectedWindow && !invalidatesHydratedHistory && existingConversation.history !== undefined && existingConversation.messagesHydrated === true;
    if (preserveSelectedWindow && existingConversation.history && !invalidatesHydratedHistory) {
        normalizedConversation.history = existingConversation.history;
    } else {
        delete normalizedConversation.history;
    }
    if (preserveSelectedWindow && (existingConversation.history || invalidatesHydratedHistory) && isArray(existingConversation.messages)) {
        normalizedConversation.messages = existingConversation.messages;
    } else {
        normalizedConversation.messages = [];
    }
};

const applyConversationList = (manager: ChatConversationListRuntime, response: readonly WebuiConversationResponse[], refreshStartedAtMs: number): boolean => {
    const existingConversations = manager.state.getConversations();
    const currentConversationId = manager.state.getCurrentConversationId();
    const nextConversations = new Map<string, Conversation>();
    const parsedConversations = parseBackendConversationList(response);
    for (const normalizedConversation of parsedConversations.values()) {
        const existingConversation = existingConversations.get(normalizedConversation.id);
        if (existingConversation) {
            mergeExistingConversationRefreshState(normalizedConversation, existingConversation, normalizedConversation.id === currentConversationId);
        }
        nextConversations.set(normalizedConversation.id, normalizedConversation);
        manager.conversationManager.markConversationPersisted(normalizedConversation.id);
    }
    for (const [conversationId, conversation] of existingConversations.entries()) {
        if (nextConversations.has(conversationId)) {
            continue;
        }
        if (conversationId === currentConversationId && conversation.isArchived === true) {
            nextConversations.set(conversationId, conversation);
            continue;
        }
        const shouldPreserve = !manager.conversationManager.isConversationPersisted(conversationId) || wasConversationModifiedAfterRefreshStart(conversation, refreshStartedAtMs);
        if (shouldPreserve) {
            nextConversations.set(conversationId, conversation);
        }
    }
    for (const [conversationId, conversation] of nextConversations) {
        const existing = existingConversations.get(conversationId);
        if (existing && existing !== conversation) {
            Object.assign(existing, conversation);
            if (!conversation.history) delete existing.history;
            nextConversations.set(conversationId, existing);
        }
    }
    manager.state.setConversations(nextConversations);
    if (!currentConversationId) {
        return false;
    }
    return !nextConversations.has(currentConversationId);
};

const refreshConversationList = async (manager: ChatConversationListRuntime): Promise<void> => {
    if (!manager.isActive()) {
        return;
    }
    const refreshStartedAtMs = serverEpochMs();
    const state = resolveConversationListRefreshState(manager);
    const refreshSequence = invalidateConversationListRefresh(manager);
    state.readingSnapshot = true;
    let shouldClearConversationSelection: boolean;
    try {
        const response = await manager.api.webui.chat.list();
        if (!manager.isActive() || state.sequence !== refreshSequence) return;
        shouldClearConversationSelection = applyConversationList(manager, response, refreshStartedAtMs);
    } finally {
        if (state.sequence === refreshSequence) state.readingSnapshot = false;
    }
    if (!manager.isActive()) {
        return;
    }
    if (shouldClearConversationSelection) {
        await manager.clearConversationSelection();
        return;
    }
    await manager.refreshConversationListUI();
};

export { captureConversationListInsertGuard, invalidateConversationListRefresh, isConversationListReadingSnapshot, refreshConversationList };
