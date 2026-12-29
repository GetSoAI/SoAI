/* SoAI - Chat presentation and render state ownership [frontend/assets/ts/pages/chat/state/ChatViewStateManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PageActionsMenuManager } from '@core/pageActionsMenu.ts';
import type { Conversation } from '@features/chat/public.ts';
import { SearchBar } from '@features/controls/public.ts';
import { IconMarkupCache } from '@core/ui/icons/iconMarkupCache.ts';
import { normalizeSearchMatchQuery } from '@core/search/searchQuery.ts';
import type { ChatSearchUiHost } from '@pages/chat/widgets/chatSearchUi.ts';

interface ConversationRenderCache {
    conversationKey: string;
    viewState: 'messages' | 'empty' | 'loading' | 'error';
    renderedHistory?: Conversation['history'];
    domIdsInOrder: string[];
    renderSignatureByDomId: Map<string, string>;
}

class ChatViewState {
    #searchQuery = '';
    #searchQueryLower = '';
    sidebarOpen = true;
    showFavoritesAtTop = false;
    readonly iconCache = new IconMarkupCache({ maxEntries: 100 });
    readonly conversationListMetricsCache = new Map<string, { updatedAt: number; isChatStreaming: boolean; logicalCount: number }>();
    conversationRenderCache: ConversationRenderCache | null = null;
    searchBar: SearchBar | null = null;
    conversationFindOpen = false;
    activeColorPickerConversationId: string | null = null;
    activeColorPickerElement: HTMLElement | null = null;
    activeColorPickerManager: PageActionsMenuManager | null = null;
    searchUiHost: ChatSearchUiHost | null = null;

    get searchQuery(): string {
        return this.#searchQuery;
    }

    get searchQueryLower(): string {
        return this.#searchQueryLower;
    }

    setSearchQuery(query: string): void {
        this.#searchQuery = query;
        this.#searchQueryLower = normalizeSearchMatchQuery(query);
    }
}

export { ChatViewState };
const setConversationRenderCacheSignature = (inputArguments: { cache: ConversationRenderCache; domId: string; signature: string | null }): void => {
    if (inputArguments.signature !== null) {
        inputArguments.cache.renderSignatureByDomId.set(inputArguments.domId, inputArguments.signature);
        return;
    }
    inputArguments.cache.renderSignatureByDomId.delete(inputArguments.domId);
};

const deleteConversationRenderCacheSignature = (cache: ConversationRenderCache, domId: string): void => {
    cache.renderSignatureByDomId.delete(domId);
};

const migrateConversationRenderCacheSignature = (inputArguments: { cache: ConversationRenderCache; previousDomId: string; nextDomId: string }): void => {
    const signature = inputArguments.cache.renderSignatureByDomId.get(inputArguments.previousDomId) ?? null;
    deleteConversationRenderCacheSignature(inputArguments.cache, inputArguments.previousDomId);
    if (signature !== null) {
        inputArguments.cache.renderSignatureByDomId.set(inputArguments.nextDomId, signature);
    }
};

export { setConversationRenderCacheSignature, deleteConversationRenderCacheSignature, migrateConversationRenderCacheSignature };
export type { ConversationRenderCache };
export interface ChatViewStateHost {
    viewState: ChatViewState;
}
