/* SoAI - Archived conversations modal controller [frontend/assets/ts/pages/chat/controllers/modals/archivedconversations/ArchivedConversationsModalController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { i18n } from '@core/i18n/index.ts';
import { shouldToggleSelectionForClick } from '@core/selection/clickGesture.ts';
import { requireModalPresenter } from '@core/modals/modalPresenter.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { debounce } from '@core/primitives/timing.ts';
import { resolveDelegatedActionElementResult } from '@core/dom/dataAction.ts';
import { ARCHIVED_CONVERSATIONS_MODAL_ID, limitConversationTitleLength } from '@features/chat/public.ts';
import { resolveArchivedConversationsModalRefs } from '@pages/chat/controllers/modals/archivedconversations/ArchivedConversationsRefsModal.ts';
import { type ArchivedConversationActionId, isArchivedConversationActionId, requireArchivedConversationTarget, resolveArchivedConversationActionErrorMessage } from '@pages/chat/controllers/modals/archivedconversations/actions.ts';
import { createArchiveState, loadArchivedConversationsPage } from '@pages/chat/controllers/modals/archivedconversations/pagination/service.ts';
import { renderArchivedConversationsModal } from '@pages/chat/controllers/modals/archivedconversations/view.ts';
import { removeArchivedConversations, saveArchivedConversationRename, startArchivedConversationRename, toggleArchivedConversationFavorite, updateArchivedConversationColor } from '@pages/chat/controllers/modals/archivedconversations/service.ts';
import type { ArchivedConversationsModalHost, ArchivedConversationsModalRefs } from '@pages/chat/controllers/modals/archivedconversations/types.ts';

const SCROLL_LOAD_THRESHOLD_PX = 64;
const SEARCH_DELAY_MS = 180;

class ArchivedConversationsModalController implements EventListenerObject {
    readonly #host: ArchivedConversationsModalHost;
    #abortController: AbortController | null = null;
    #refs: ArchivedConversationsModalRefs | null = null;
    #mutating = false;
    #state = createArchiveState('');
    readonly #search = debounce(() => {
        const refs = this.#refs;
        if (refs) terminateHandledPromise(this.#load(refs, toTrimmedString(refs.searchInput.value)));
    }, SEARCH_DELAY_MS);

    constructor(host: ArchivedConversationsModalHost) {
        this.#host = host;
    }

    async open(): Promise<void> {
        this.dispose();
        const presenter = requireModalPresenter();
        presenter.open(ARCHIVED_CONVERSATIONS_MODAL_ID, { owner: this.#host.pageContext.presentationOwner });
        const root = presenter.requireElement(ARCHIVED_CONVERSATIONS_MODAL_ID);
        const refs = resolveArchivedConversationsModalRefs(root);
        this.#abortController = new AbortController();
        this.#refs = refs;
        this.#bind(refs);
        refs.searchInput.value = '';
        await this.#load(refs, '');
    }

    dispose(): void {
        this.#search.cancel();
        this.#mutating = false;
        this.#state.request.abort();
        this.#state = createArchiveState('');
        this.#abortController?.abort();
        this.#abortController = null;
        this.#refs = null;
    }

    #bind(refs: ArchivedConversationsModalRefs): void {
        const signal = this.#requireSignal();
        refs.root.addEventListener('click', this, { signal });
        refs.root.addEventListener('change', this, { signal });
        refs.root.addEventListener('input', this, { signal });
        refs.root.addEventListener('core.modal.close', this, { signal });
        refs.scrollContainer.addEventListener('scroll', this, { signal });
    }

    #requireSignal(): AbortSignal {
        if (!this.#abortController) {
            throw new Error('Archived conversations modal abort controller is not active');
        }
        return this.#abortController.signal;
    }

    handleEvent(event: Event): void {
        if (!this.#refs) {
            throw new Error('Archived conversations modal refs are not active');
        }
        const refs = this.#refs;
        if (event.type === 'click') this.#handleClick(refs, event);
        else if (event.type === 'input' && event.target === refs.searchInput) this.#search();
        else if ((event.type === 'input' || event.type === 'change') && event.target instanceof HTMLInputElement && event.target.classList.contains('archived-conversation-title-input')) this.#syncRenameDraftInput(event.target);
        else if (event.type === 'scroll') this.#handleScroll(refs);
        else if (event.type === 'core.modal.close') this.dispose();
    }

    #syncRenameDraftInput(target: HTMLInputElement): void {
        const draft = limitConversationTitleLength(target.value);
        if (target.value !== draft) {
            target.value = draft;
        }
        this.#state.renameDraft = draft;
    }

    async #load(refs: ArchivedConversationsModalRefs, query?: string): Promise<void> {
        if (this.#mutating) return;
        try {
            const next = await loadArchivedConversationsPage(this.#host, this.#state, this.#requireSignal(), query);
            if (!next || refs !== this.#refs) return;
            this.#state = next;
            this.#renderIfActive(refs);
        } catch (error) {
            if (refs === this.#refs) this.#handleError(ensureError(error), i18n.t('chat.archive.errors.loadFailed'));
        }
    }

    #handleClick(refs: ArchivedConversationsModalRefs, event: Event): void {
        if (this.#mutating) return;
        const actionResult = resolveDelegatedActionElementResult({
            root: refs.root,
            event,
            preventDefault: 'interactive',
            stopPropagation: true,
            mouseButton: 'primary',
            ignoreDisabled: true
        });
        if (actionResult.type !== 'action') {
            this.#closeColorPickerOnOutsideClick(refs, event);
            return;
        }
        const action = actionResult.actionElement.dataset.action;
        if (!isArchivedConversationActionId(action)) {
            throw new Error(`Archived conversations modal received unsupported action ${action}`);
        }
        const item = actionResult.actionElement.closest('.archived-conversation-item');
        const conversationId = requireArchivedConversationTarget(action, item instanceof HTMLElement ? item.dataset['id'] : null);
        if (action === 'archive:open' && this.#state.selectionActive && !shouldToggleSelectionForClick(event, this.#state.selectedIds.has(conversationId))) return;
        void this.#dispatchAction(refs, action, conversationId, actionResult.actionElement).catch((error) => {
            if (refs === this.#refs) this.#handleError(ensureError(error), resolveArchivedConversationActionErrorMessage(action));
        });
    }

    #closeColorPickerOnOutsideClick(refs: ArchivedConversationsModalRefs, event: Event): void {
        if (this.#state.colorPickerOpenId === null) {
            return;
        }
        const target = event.target;
        if (target instanceof Element && target.closest('.chat-conversation-color-picker')) {
            return;
        }
        this.#state.colorPickerOpenId = null;
        this.#renderIfActive(refs);
    }

    async #dispatchAction(refs: ArchivedConversationsModalRefs, action: ArchivedConversationActionId, conversationId: string, target: HTMLElement): Promise<void> {
        if (action === 'archive:open-color-picker') {
            this.#state.colorPickerOpenId = this.#state.colorPickerOpenId === conversationId ? null : conversationId;
            this.#renderIfActive(refs);
            return;
        }
        const keepsPickerOpen = action === 'archive:select-color' || action === 'archive:favorite' || (action === 'archive:open' && target.closest('.chat-conversation-color-picker') !== null);
        if (!keepsPickerOpen) {
            this.#state.colorPickerOpenId = null;
        }
        if (action === 'archive:enter-select-mode') this.#state.selectionActive = true;
        else if (action === 'archive:exit-select-mode') {
            this.#state.selectionActive = false;
            this.#state.selectedIds.clear();
        } else if (action === 'archive:select') this.#toggleSelection(conversationId);
        else if (action === 'archive:open') this.#handleRowOpen(conversationId, target);
        else if (action === 'archive:rename-start') startArchivedConversationRename(this.#state, conversationId);
        else if (action === 'archive:rename-cancel') this.#cancelRename(conversationId);
        else {
            this.#mutating = true;
            this.#state.request.abort();
            try {
                if (action === 'archive:unarchive' || action === 'archive:batch-unarchive') await removeArchivedConversations(this.#host, this.#state, 'unarchive', conversationId);
                else if (action === 'archive:delete' || action === 'archive:batch-delete') await removeArchivedConversations(this.#host, this.#state, 'delete', conversationId);
                else if (action === 'archive:favorite') await toggleArchivedConversationFavorite(this.#host, this.#state, conversationId);
                else if (action === 'archive:select-color') await updateArchivedConversationColor(this.#host, this.#state, conversationId, target.dataset['color'] ?? '');
                else if (action === 'archive:rename-save') await saveArchivedConversationRename(this.#host, this.#state, conversationId);
            } finally {
                if (refs === this.#refs) {
                    this.#mutating = false;
                    this.#renderIfActive(refs);
                    if (toTrimmedString(refs.searchInput.value) !== this.#state.query) this.#search();
                }
            }
            return;
        }
        this.#renderIfActive(refs);
    }

    #handleScroll(refs: ArchivedConversationsModalRefs): void {
        const remaining = refs.scrollContainer.scrollHeight - refs.scrollContainer.scrollTop - refs.scrollContainer.clientHeight;
        if (remaining > SCROLL_LOAD_THRESHOLD_PX) {
            return;
        }
        terminateHandledPromise(this.#load(refs));
    }

    #handleRowOpen(conversationId: string, target: HTMLElement): void {
        if (this.#state.selectionActive) {
            this.#toggleSelection(conversationId);
            return;
        }
        if (!target.closest('.archived-conversation-actions')) {
            this.#openConversation(conversationId);
        }
    }

    #toggleSelection(conversationId: string): void {
        if (this.#state.selectedIds.has(conversationId)) {
            this.#state.selectedIds.delete(conversationId);
        } else {
            this.#state.selectedIds.add(conversationId);
        }
    }

    #openConversation(conversationId: string): void {
        this.#host.openConversationEnsuringLoaded(conversationId);
        requireModalPresenter().close(ARCHIVED_CONVERSATIONS_MODAL_ID);
    }

    #cancelRename(conversationId: string): void {
        if (this.#state.renamingId !== conversationId) {
            throw new Error('Archived conversation rename cancel does not match the active rename id');
        }
        this.#state.renamingId = null;
    }

    #renderIfActive(refs: ArchivedConversationsModalRefs): void {
        if (refs !== this.#refs) {
            return;
        }
        renderArchivedConversationsModal(this.#host, refs, this.#state);
    }

    #handleError(error: Error, message: string): void {
        if (isAbortError(error) || !this.#abortController || this.#abortController.signal.aborted) {
            return;
        }
        this.#host.feedback.handle(error, 'Archived conversations action failed');
        this.#host.feedback.show(message, 'error');
    }
}

export { ArchivedConversationsModalController };
