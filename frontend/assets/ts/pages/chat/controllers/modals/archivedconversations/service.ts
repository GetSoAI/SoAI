/* SoAI - Archived conversations modal mutations [frontend/assets/ts/pages/chat/controllers/modals/archivedconversations/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { limitConversationTitleLength, sanitizeTitle } from '@features/chat/public.ts';
import type { ArchivedConversationsModalHost, ArchivedConversationsModalState } from '@pages/chat/controllers/modals/archivedconversations/types.ts';
import { confirmConversationRemovals } from '@pages/chat/controllers/conversationDeletionDomain.ts';

const requireArchivedConversation = (state: ArchivedConversationsModalState, conversationId: string): ArchivedConversationsModalState['conversations'][number] => {
    const conversation = state.conversations.find((entry) => entry.id === conversationId) ?? null;
    if (!conversation) {
        throw new Error(`Archived conversation is not loaded in the modal: ${conversationId}`);
    }
    return conversation;
};

const removeArchivedConversations = async (host: ArchivedConversationsModalHost, state: ArchivedConversationsModalState, operation: 'delete' | 'unarchive', conversationId: string): Promise<void> => {
    const ids = conversationId ? [conversationId] : [...state.selectedIds];
    const rows = new Map(state.conversations.map((row) => [row.id, row]));
    if (ids.some((id) => !rows.has(id))) throw new Error('Archived conversation selection is no longer loaded');
    const removed = new Set<string>();
    try {
        if (operation === 'delete') {
            await confirmConversationRemovals(
                {
                    owner: host.pageContext.presentationOwner,
                    participant: (id) => rows.get(id)?.participant ?? null,
                    deleteConversations: host.deleteArchivedConversations
                },
                ids,
                conversationId ? rows.get(conversationId)?.title : '',
                removed
            );
        } else {
            for (const id of ids) {
                const participant = rows.get(id)?.participant;
                if (participant) await participant.archive();
                else await host.api.webui.chat.updateArchived(id, false);
                removed.add(id);
            }
        }
    } finally {
        if (removed.size) {
            state.conversations = state.conversations.filter((row) => !removed.has(row.id));
            state.totalCount = Math.max(0, state.totalCount - removed.size);
            for (const id of removed) state.selectedIds.delete(id);
            if (!conversationId && !state.selectedIds.size) state.selectionActive = false;
            if (operation === 'unarchive') await host.refreshSidebarConversationList();
        }
    }
};

const toggleArchivedConversationFavorite = async (host: ArchivedConversationsModalHost, state: ArchivedConversationsModalState, conversationId: string): Promise<void> => {
    const conversation = requireArchivedConversation(state, conversationId);
    if (conversation.participant) await conversation.participant.favorite();
    else await host.api.webui.chat.updateFavorite(conversationId, !conversation.isFavorite);
    conversation.isFavorite = !conversation.isFavorite;
};

const updateArchivedConversationColor = async (host: ArchivedConversationsModalHost, state: ArchivedConversationsModalState, conversationId: string, color: string): Promise<void> => {
    const conversation = requireArchivedConversation(state, conversationId);
    if (conversation.participant) await conversation.participant.color(color);
    else await host.api.webui.chat.updateColor(conversationId, color);
    conversation.color = color;
};

const startArchivedConversationRename = (state: ArchivedConversationsModalState, conversationId: string): void => {
    const conversation = requireArchivedConversation(state, conversationId);
    state.renamingId = conversationId;
    state.renameDraft = limitConversationTitleLength(sanitizeTitle(conversation.title));
};

const saveArchivedConversationRename = async (host: ArchivedConversationsModalHost, state: ArchivedConversationsModalState, conversationId: string): Promise<void> => {
    if (state.renamingId !== conversationId) {
        throw new Error('Archived conversation rename save does not match the active rename id');
    }
    const conversation = requireArchivedConversation(state, conversationId);
    const title = sanitizeTitle(limitConversationTitleLength(state.renameDraft));
    if (conversation.participant) await conversation.participant.save(title);
    else await host.api.webui.chat.updateTitle(conversationId, title);
    conversation.title = title;
    state.renamingId = null;
};

export { removeArchivedConversations, saveArchivedConversationRename, startArchivedConversationRename, toggleArchivedConversationFavorite, updateArchivedConversationColor };
