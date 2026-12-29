/* SoAI - Chat conversation and model selection state [frontend/assets/ts/pages/chat/state/ChatConversationStateManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ModelData } from '@core/types/modelTypes.ts';
import type { Conversation } from '@features/chat/public.ts';
import { IDLE_SELECTED_CONVERSATION_HYDRATION_STATE, type SelectedConversationHydrationState } from '@pages/chat/state/chatConversationHydrationState.ts';
import type { ArchivedEntry } from '@pages/chat/controllers/modals/archivedconversations/types.ts';
import type { ChatConversationRenameState, ParticipantTitle } from '@pages/chat/state/chatConversationRenameState.ts';

interface ChatModelAvailability {
    getModelStreamHasPayload(): boolean;
    hasSelectableModels(): boolean;
    isModelAvailable(modelId: string): boolean;
}

class ChatConversationState {
    constructor(readonly recipients?: { refreshAvatar(): void; open(threadId: string): Promise<void>; leave(signal?: AbortSignal | null): Promise<void> }) {}
    peopleSession: import('@pages/chat/controllers/people/PeopleSession.ts').PeopleSession | null = null;
    peopleCatalog: { start(): Promise<void>; reconnect(): void; dispose(): void; participant(key: string): ParticipantTitle | null; open(key: string): Promise<void>; archived(signal: AbortSignal, modalSignal: AbortSignal): Promise<ArchivedEntry[]> } | null = null;
    readonly removingPeopleThreads = new Set<string>();
    peopleRows: PeopleRow[] = [];
    recipientName: string | null = null;
    peopleThreadId: string | null = null;
    conversations = new Map<string, Conversation>();
    activeChatConversationIds = new Set<string>();
    backgroundConversationIds = new Set<string>();
    models: ModelData[] = [];
    modelIndex = new Map<string, ModelData>();
    modelStreamHasPayload = false;
    modelAvailability: ChatModelAvailability | null = null;
    #currentConversationId: string | null = null;
    readonly #selectionListeners = new Set<() => void>();
    #currentModel: string | null = null;
    currentModelGeneration = 0;
    selectedConversationHydrationState: SelectedConversationHydrationState = { ...IDLE_SELECTED_CONVERSATION_HYDRATION_STATE };
    conversationRenameState: ChatConversationRenameState | null = null;

    get currentConversationId(): string | null {
        return this.#currentConversationId;
    }

    set currentConversationId(conversationId: string | null) {
        if (conversationId === this.#currentConversationId) return;
        this.#currentConversationId = conversationId;
        for (const listener of this.#selectionListeners) listener();
    }

    subscribeSelection(listener: () => void): () => void {
        this.#selectionListeners.add(listener);
        return () => this.#selectionListeners.delete(listener);
    }

    get currentModel(): string | null {
        return this.#currentModel;
    }

    set currentModel(model: string | null) {
        this.#currentModel = model;
        this.currentModelGeneration += 1;
    }

    applyAuthoritativeCurrentModel(model: string | null, capturedGeneration: number): boolean {
        if (this.currentModelGeneration !== capturedGeneration) return false;
        this.#currentModel = model;
        return true;
    }
}

export type PeopleRow = { key: string; color?: string | null; favorite?: boolean; title: string; subtitle: string; threadId: string | null };
export { ChatConversationState };
export type { ChatModelAvailability };
export interface ChatConversationStateHost {
    conversationState: ChatConversationState;
}
