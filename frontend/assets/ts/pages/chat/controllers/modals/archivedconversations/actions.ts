/* SoAI - Archived conversations modal action contract [frontend/assets/ts/pages/chat/controllers/modals/archivedconversations/actions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { peopleThreadId } from '@core/chat/conversationIdentifier.ts';
import { i18n } from '@core/i18n/index.ts';
import { hasOwn, isString } from '@core/typeGuards.ts';
import { requireConversationId } from '@features/chat/public.ts';

const ACTION_SCOPE = {
    'archive:batch-delete': 'toolbar',
    'archive:batch-unarchive': 'toolbar',
    'archive:enter-select-mode': 'toolbar',
    'archive:exit-select-mode': 'toolbar',
    'archive:delete': 'row',
    'archive:favorite': 'row',
    'archive:open': 'row',
    'archive:open-color-picker': 'row',
    'archive:rename-cancel': 'row',
    'archive:rename-save': 'row',
    'archive:rename-start': 'row',
    'archive:select': 'row',
    'archive:select-color': 'row',
    'archive:unarchive': 'row'
};

export type ArchivedConversationActionId = keyof typeof ACTION_SCOPE;

const isArchivedConversationActionId = (value: string | undefined): value is ArchivedConversationActionId => isString(value) && hasOwn(ACTION_SCOPE, value);

const requireArchivedConversationTarget = (action: ArchivedConversationActionId, value: string | null | undefined): string => {
    if (ACTION_SCOPE[action] === 'toolbar') {
        return '';
    }
    if (value && peopleThreadId(value)) return value;
    return requireConversationId(value, 'Archived conversation action');
};

const resolveArchivedConversationActionErrorMessage = (action: ArchivedConversationActionId): string => {
    if (action === 'archive:batch-unarchive' || action === 'archive:unarchive') {
        return i18n.t('chat.archive.errors.unarchiveFailed');
    }
    if (action === 'archive:batch-delete') {
        return i18n.t('chat.toolbar.batchDeleteFailed');
    }
    if (action === 'archive:delete') {
        return i18n.t('chat.conversation.deleteFailed');
    }
    if (action === 'archive:favorite') {
        return i18n.t('chat.conversation.favoriteUpdateFailed');
    }
    if (action === 'archive:rename-save') {
        return i18n.t('chat.conversation.renameFailed');
    }
    if (action === 'archive:select-color') {
        return i18n.t('chat.conversation.colorUpdateFailed');
    }
    return i18n.t('chat.archive.errors.loadFailed');
};

export { isArchivedConversationActionId, requireArchivedConversationTarget, resolveArchivedConversationActionErrorMessage };
