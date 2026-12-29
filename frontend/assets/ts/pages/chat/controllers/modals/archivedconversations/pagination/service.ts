/* SoAI - Archived conversations modal pagination [frontend/assets/ts/pages/chat/controllers/modals/archivedconversations/pagination/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import { parseArchivedConversationSearchResponse, parseArchivedConversationsPage } from '@features/chat/public.ts';
import type { ArchivedConversationsModalHost, ArchivedConversationsModalState } from '@pages/chat/controllers/modals/archivedconversations/types.ts';

const createArchiveState = (query: string): ArchivedConversationsModalState => ({
    conversations: [],
    totalCount: 0,
    nextCursor: null,
    query,
    request: new LifecycleScope(),
    selectedIds: new Set(),
    selectionActive: false,
    renamingId: null,
    renameDraft: '',
    colorPickerOpenId: null
});

const loadArchivedConversationsPage = async (host: Pick<ArchivedConversationsModalHost, 'api' | 'archivedPeople'>, state: ArchivedConversationsModalState, modalSignal: AbortSignal, query?: string): Promise<ArchivedConversationsModalState | null> => {
    const { request } = state;
    const cursor = query === undefined ? state.nextCursor : null;
    if (modalSignal.aborted || (query === undefined && (!cursor || request.controller))) return null;
    const run = request.begin();
    const { signal } = run;
    const chat = host.api.webui.chat;
    try {
        const models = query
            ? chat.searchArchived({ q: query, limit: 200 }, { signal }).then((response) => ({
                  conversations: parseArchivedConversationSearchResponse(response),
                  totalCount: response.length,
                  nextCursor: null
              }))
            : chat.listArchived({ limit: 50, beforeLastModifiedAtMs: cursor?.lastModifiedAtMs, beforeId: cursor?.id }, { signal }).then(parseArchivedConversationsPage);
        const [page, people] = await Promise.all([models, cursor ? [] : (host.archivedPeople?.(signal, modalSignal) ?? [])]);
        if (modalSignal.aborted || !request.isCurrent(run)) return null;
        const next = query === undefined ? state : createArchiveState(query);
        const needle = next.query.toLowerCase();
        const matches = needle ? people.filter((row) => row.title.toLowerCase().includes(needle)) : people;
        next.conversations = [...next.conversations, ...matches, ...page.conversations];
        next.totalCount = page.totalCount + next.conversations.filter((row) => row.participant).length;
        next.nextCursor = page.nextCursor;
        return next;
    } catch (error) {
        if (modalSignal.aborted || !request.isCurrent(run)) return null;
        request.abort();
        throw error;
    } finally {
        request.complete(run);
    }
};

export { createArchiveState, loadArchivedConversationsPage };
