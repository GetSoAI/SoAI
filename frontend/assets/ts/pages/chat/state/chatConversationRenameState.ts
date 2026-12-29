/* SoAI - Chat page conversation rename state [frontend/assets/ts/pages/chat/state/chatConversationRenameState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export interface ParticipantTitle {
    key: string;
    title: string;
    readonly removing: boolean;
    save(title: string): Promise<void>;
    color(value: string | null): Promise<void>;
    archive(): Promise<void>;
    favorite(): Promise<void>;
    prepareRemoval(): Promise<(() => Promise<boolean>) | null>;
}

type ChatConversationRenameScope = 'header' | 'sidebar';

type ChatConversationRenameState = {
    scope: ChatConversationRenameScope;
    conversationId: string;
    originalTitle: string;
    saveParticipantTitle?: (title: string) => Promise<void>;
    draft: string;
};

export type { ChatConversationRenameScope, ChatConversationRenameState };
