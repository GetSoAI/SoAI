/* SoAI - Chat page batch operations [frontend/assets/ts/pages/chat/widgets/conversationtoolbar/batchOperations.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { isArchiveLimitError } from '@pages/chat/controllers/chatconversationactionscontroller/operations.ts';
import type { ParticipantTitle } from '@pages/chat/state/chatConversationRenameState.ts';
import type { NotificationType } from '@core/ui/notifications/notifications.ts';
import type { Conversation } from '@features/chat/public.ts';
import { confirmConversationRemovals, type ConversationRemovalHost } from '@pages/chat/controllers/conversationDeletionDomain.ts';

interface BatchOperationDependencies {
    showNotification(message: string, type: NotificationType): void;
    refreshConversationsUI(): Promise<void>;
    invalidateChatMarkup(scope: 'current' | 'list' | 'both'): void;
    saveChatState(force?: boolean): void;
    exitSelectMode?: (() => void) | undefined;
}

interface BatchDeleteDependencies extends BatchOperationDependencies, Required<ConversationRemovalHost> {
    exitSelectMode(): void;
}

interface BatchCloneDependencies extends BatchOperationDependencies {
    conversations: Map<string, Conversation>;
    createConversationId(): string;
    cloneConversation(sourceConversationId: string, targetConversationId: string): Promise<Conversation>;
    revealConversationInList(conversationId: string): Promise<boolean>;
}

interface BatchArchiveDependencies extends BatchOperationDependencies {
    participant(id: string): ParticipantTitle | null;
    setArchived(conversationId: string, isArchived: boolean): Promise<void>;
    exitSelectMode(): void;
}

const finalizeBatchOperation = async (dependencies: BatchOperationDependencies): Promise<void> => {
    dependencies.exitSelectMode?.();
    dependencies.saveChatState(true);
    dependencies.invalidateChatMarkup('current');
    await dependencies.refreshConversationsUI();
};

const executeBatchDelete = async (dependencies: BatchDeleteDependencies, selectedIds: readonly string[]): Promise<void> => {
    let deletedCount: number | null;
    try {
        deletedCount = await confirmConversationRemovals(dependencies, selectedIds);
    } catch (error) {
        await finalizeBatchOperation(dependencies);
        dependencies.showNotification(i18n.t('chat.toolbar.batchDeleteFailed'), 'error');
        throw error;
    }
    if (deletedCount === null) return;
    await finalizeBatchOperation(dependencies);
    if (deletedCount > 0) {
        dependencies.showNotification(i18n.t('chat.toolbar.batchDeleteSuccess', { count: deletedCount }), 'success');
    }
};

const executeBatchClone = async (dependencies: BatchCloneDependencies, selectedIds: readonly string[]): Promise<void> => {
    if (selectedIds.length === 0) {
        return;
    }
    let clonedCount = 0;
    let lastClonedConversationId: string | null = null;
    let lastError: Error | null = null;
    for (const conversationId of selectedIds) {
        const initialSource = dependencies.conversations.get(conversationId);
        if (!initialSource) continue;
        try {
            const cloned = await dependencies.cloneConversation(conversationId, dependencies.createConversationId());
            dependencies.conversations.set(cloned.id, cloned);
            clonedCount += 1;
            lastClonedConversationId = cloned.id;
        } catch (error) {
            lastError = ensureError(error);
        }
    }
    await finalizeBatchOperation(dependencies);
    if (lastClonedConversationId !== null) await dependencies.revealConversationInList(lastClonedConversationId);
    if (lastError) {
        dependencies.showNotification(i18n.t('chat.toolbar.batchCloneFailed'), 'error');
        throw lastError;
    }
    if (clonedCount > 0) {
        dependencies.showNotification(i18n.t('chat.toolbar.batchCloneSuccess', { count: clonedCount }), 'success');
    }
};

const executeBatchArchive = async (dependencies: BatchArchiveDependencies, selectedIds: readonly string[]): Promise<void> => {
    if (selectedIds.length === 0) {
        return;
    }
    let archivedCount = 0;
    let lastError: Error | null = null;
    for (const conversationId of selectedIds) {
        try {
            const participant = dependencies.participant(conversationId);
            if (participant) await participant.archive();
            else await dependencies.setArchived(conversationId, true);
            archivedCount += 1;
        } catch (error) {
            const runtimeError = ensureError(error);
            if (isArchiveLimitError(runtimeError)) {
                dependencies.showNotification(i18n.t('chat.archive.errors.limitReached'), 'error');
                break;
            }
            lastError = runtimeError;
        }
    }
    await finalizeBatchOperation(dependencies);
    if (lastError) {
        dependencies.showNotification(i18n.t('chat.archive.errors.archiveFailed'), 'error');
        throw lastError;
    }
    if (archivedCount > 0) {
        dependencies.showNotification(i18n.t('chat.toolbar.batchArchiveSuccess', { count: archivedCount }), 'success');
    }
};

export { executeBatchArchive, executeBatchClone, executeBatchDelete };
export type { BatchArchiveDependencies, BatchCloneDependencies, BatchDeleteDependencies };
