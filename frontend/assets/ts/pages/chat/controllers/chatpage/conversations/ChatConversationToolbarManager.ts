/* SoAI - Chat conversation toolbar and archived conversation ownership [frontend/assets/ts/pages/chat/controllers/chatpage/conversations/ChatConversationToolbarManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { deleteConfirmedModelConversations } from '@pages/chat/controllers/conversationDeletionDomain.ts';
import { peopleThreadId } from '@core/chat/conversationIdentifier.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { requireNonNull } from '@core/assertions.ts';
import type { SanitizerApi } from '@core/pagecontext/public.ts';
import type { ChatPageApi } from '@features/chat/public.ts';
import { initializeConversationToolbarForPage, runBatchArchiveForPage, runConversationCloneForPage, runBatchDeleteForPage, type ToolbarWiringHost } from '@pages/chat/controllers/chatpage/construction/toolbarWiring.ts';
import { ArchivedConversationsModalController } from '@pages/chat/controllers/modals/archivedconversations/ArchivedConversationsModalController.ts';
import type { ConversationToolbarController } from '@pages/chat/widgets/conversationtoolbar/toolbarController.ts';
import type { ChatUiTaskScopeHost } from '@pages/chat/controllers/chatpage/runtime/ChatUiTaskScopeManager.ts';
import type { SelectionState } from '@core/selection/state.ts';

interface ChatConversationToolbarDependencies extends ToolbarWiringHost, ChatUiTaskScopeHost {
    pageContext: { readonly presentationOwner: PresentationOwner; sanitizer: SanitizerApi };
    api: ChatPageApi;
    conversationSelection: SelectionState;
}

class ChatConversationToolbarManager {
    readonly #page: ChatConversationToolbarDependencies;
    #archivedModal: ArchivedConversationsModalController | null = null;
    #controller: ConversationToolbarController | null = null;
    #renderExit: (() => void) | null = null;

    constructor(page: ChatConversationToolbarDependencies) {
        this.#page = page;
    }

    initialize(): void {
        this.#controller?.dispose();
        this.#renderExit?.();
        this.#controller = initializeConversationToolbarForPage(this.#page, this.#page.conversationSelection);
        this.#renderExit = this.#page.conversationView.onRendered(() => this.updateMetrics());
    }

    dispose(): void {
        this.#controller?.dispose();
        this.#controller = null;
        this.#renderExit?.();
        this.#renderExit = null;
        this.#archivedModal?.dispose();
        this.#archivedModal = null;
    }

    updateMetrics(): void {
        this.#controller?.updateMetrics();
    }

    toggleExpanded(): void {
        this.#requireController().toggleExpanded();
    }

    enterSelectMode(): void {
        this.#requireController().enterSelectMode();
    }

    exitSelectMode(): void {
        this.#requireController().exitSelectMode();
    }

    selectConversation(conversationId: string): void {
        if (!this.#page.conversationState.conversations.has(conversationId) && !this.#page.conversationState.peopleCatalog?.participant(conversationId)) throw new Error('Conversation is required for selection');
        this.#requireController().enterSelectMode(conversationId);
    }

    selectedIds(): readonly string[] {
        return this.#page.conversationSelection.list();
    }

    isSelectionActive(): boolean {
        return this.#page.conversationSelection.isActive();
    }

    isConversationSelected(conversationId: string): boolean {
        return this.#page.conversationSelection.has(conversationId);
    }

    toggleConversationSelection(conversationId: string): void {
        this.#requireController().handleConversationClick(conversationId);
    }

    async executeBatchDelete(): Promise<void> {
        await runBatchDeleteForPage(this.#page, this.#requireController());
    }

    async cloneConversation(conversationId: string): Promise<void> {
        await runConversationCloneForPage(this.#page, this.#requireController(), conversationId);
    }

    async executeBatchClone(): Promise<void> {
        await runConversationCloneForPage(this.#page, this.#requireController());
    }

    async executeBatchArchive(): Promise<void> {
        await runBatchArchiveForPage(this.#page, this.#requireController());
    }

    openArchivedConversations(): void {
        this.#controller?.collapse();
        this.#page.taskScope.run('chat:openArchivedConversations', async () => {
            this.#archivedModal?.dispose();
            this.#archivedModal = new ArchivedConversationsModalController({
                feedback: this.#page.feedback,
                pageContext: this.#page.pageContext,
                api: this.#page.api,
                getCachedIcon: (name, options) => this.#page.presentation.cachedIcon(name, options),
                archivedPeople: async (signal, modalSignal) => this.#page.conversationState.peopleCatalog?.archived(signal, modalSignal) ?? [],
                openConversationEnsuringLoaded: (conversationId) => {
                    const thread = peopleThreadId(conversationId);
                    if (thread) this.#page.taskScope.run('chat:openArchivedConversations', async () => this.#page.conversationState.recipients?.open(thread));
                    else this.#page.conversationView.requireActions().openConversationEnsuringLoaded(conversationId);
                },
                deleteArchivedConversations: (ids, removed) => this.deleteArchivedConversations(ids, removed),
                refreshSidebarConversationList: () => this.#page.conversationRuntime.requireStorage().refreshConversationList()
            });
            await this.#archivedModal.open();
        });
    }

    async deleteArchivedConversations(conversationIds: readonly string[], removed: Set<string>): Promise<void> {
        const completed = await this.#page.taskScope.runResult('chat:batchOperation', async () => {
            const loaded: string[] = [];
            const archived: string[] = [];
            for (const id of conversationIds) {
                if (this.#page.conversationState.conversations.has(id)) loaded.push(id);
                else archived.push(id);
            }
            if (loaded.length) await deleteConfirmedModelConversations(this.#page, loaded, removed);
            if (archived.length) {
                const { deletedIds } = await this.#page.api.webui.chat.batchDelete(archived);
                for (const id of deletedIds) removed.add(id);
            }
            return true;
        });
        if (!completed) throw new Error('Archived conversation delete task did not produce a result');
    }

    #requireController(): ConversationToolbarController {
        return requireNonNull(this.#controller, 'ChatPage requires a conversation toolbar controller');
    }
}

export { ChatConversationToolbarManager };
export type { ChatConversationToolbarDependencies };
