/* SoAI - Archived conversations modal types [frontend/assets/ts/pages/chat/controllers/modals/archivedconversations/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import type { SanitizerApi } from '@core/pagecontext/public.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import type { ArchivedRow, ArchivedConversationsCursor, ChatPageApi } from '@features/chat/public.ts';
import type { PageFeedbackOwnerHost } from '@core/routing/pages/basepagecore/PageFeedback.ts';

export type ArchivedEntry = ArchivedRow & { participant?: import('@pages/chat/state/chatConversationRenameState.ts').ParticipantTitle };

interface ArchivedConversationsModalHost extends PageFeedbackOwnerHost {
    pageContext: { readonly presentationOwner: PresentationOwner; sanitizer: SanitizerApi };
    api: ChatPageApi;
    archivedPeople?(signal: AbortSignal, modalSignal: AbortSignal): Promise<ArchivedEntry[]>;
    getCachedIcon(name: IconName, options?: IconOptions): TrustedHtml;
    openConversationEnsuringLoaded(conversationId: string): void;
    deleteArchivedConversations(conversationIds: readonly string[], removed: Set<string>): Promise<void>;
    refreshSidebarConversationList(): Promise<void>;
}

interface ArchivedConversationsModalRefs {
    root: HTMLElement;
    searchInput: HTMLInputElement;
    scrollContainer: HTMLElement;
    listContainer: HTMLElement;
    statusElement: HTMLElement;
    totalElement: HTMLElement;
    selectedElement: HTMLElement;
    selectButton: HTMLButtonElement;
    batchActionsContainer: HTMLElement;
    batchUnarchiveButton: HTMLButtonElement;
    batchDeleteButton: HTMLButtonElement;
    exitSelectButton: HTMLButtonElement;
}

interface ArchivedConversationsModalState {
    conversations: ArchivedEntry[];
    totalCount: number;
    nextCursor: ArchivedConversationsCursor | null;
    readonly query: string;
    readonly request: LifecycleScope;
    selectedIds: Set<string>;
    selectionActive: boolean;
    renamingId: string | null;
    renameDraft: string;
    colorPickerOpenId: string | null;
}

export type { ArchivedConversationsModalHost, ArchivedConversationsModalRefs, ArchivedConversationsModalState };
