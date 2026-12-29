/* SoAI - Conversation deletion confirmation and mixed selection handling [frontend/assets/ts/pages/chat/controllers/conversationDeletionDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { uniqueStringsPreserveOrder } from '@core/normalize.ts';
import { parseConversationId, peopleThreadId } from '@core/chat/conversationIdentifier.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import type { ChatConversationViewHost } from '@pages/chat/controllers/chatpage/conversations/contracts.ts';
import type { ParticipantTitle } from '@pages/chat/state/chatConversationRenameState.ts';
import { i18n } from '@core/i18n/index.ts';

const confirmConversationDeletion = (owner: PresentationOwner, count: number, names: string): Promise<boolean> => {
    const single = count === 1;
    const question = single ? (names ? i18n.t('chat.conversation.deleteNamedConfirm', { name: names }) : i18n.t('chat.conversation.deleteConfirm')) : i18n.t('chat.toolbar.batchDeleteConfirm', { count: i18n.formatNumber(count) });
    return requireDialogsService().showConfirmation({
        owner,
        title: single ? i18n.t('chat.conversation.deleteConfirmationTitle') : i18n.t('chat.toolbar.batchDeleteTitle'),
        message: question,
        irreversible: true,
        description: single ? '' : names,
        confirmText: i18n.t('common.delete'),
        cancelText: i18n.t('common.cancel'),
        variant: 'delete'
    });
};

const deleteConfirmedModelConversations = async (host: ChatConversationViewHost, ids: readonly string[], removed: Set<string>): Promise<void> => {
    const deleted = await host.conversationView.requireActions().deleteConversations(ids, { confirm: false, notify: false, batchNotify: true });
    for (const id of deleted) removed.add(id);
};

export interface ConversationRemovalHost {
    readonly owner: PresentationOwner;
    participant(id: string): ParticipantTitle | null;
    deleteConversations?(ids: readonly string[], removed: Set<string>): Promise<void>;
}

const confirmConversationRemovals = async (host: ConversationRemovalHost, ids: readonly string[], label = '', removed = new Set<string>()): Promise<number | null> => {
    const initialSize = removed.size;
    const models: string[] = [];
    const removals = new Map<string, () => Promise<boolean>>();
    for (const id of uniqueStringsPreserveOrder(ids)) {
        if (!peopleThreadId(id)) {
            if (!host.deleteConversations || parseConversationId(id) !== id) throw new Error('Invalid conversation removal target');
            models.push(id);
            continue;
        }
        const participant = host.participant(id);
        if (participant?.key !== id) return null;
        const remove = await participant.prepareRemoval();
        if (!remove) return null;
        removals.set(id, remove);
    }
    const count = models.length + removals.size;
    if (!count || !(await confirmConversationDeletion(host.owner, count, label))) return null;
    for (const [id, remove] of removals) {
        if (!(await remove())) throw new Error('Private conversation changed during deletion.');
        removed.add(id);
    }
    if (models.length) await host.deleteConversations?.(models, removed);
    return removed.size - initialSize;
};

export { confirmConversationDeletion, confirmConversationRemovals, deleteConfirmedModelConversations };
