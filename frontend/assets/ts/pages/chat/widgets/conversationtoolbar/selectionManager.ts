/* SoAI - Chat page selection manager [frontend/assets/ts/pages/chat/widgets/conversationtoolbar/selectionManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { peopleThreadId } from '@core/chat/conversationIdentifier.ts';
import { dom } from '@core/dom/dom.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { syncSelectionActionVisibility, syncSelectionToolbarVisibility } from '@core/selection/toolbarVisibility.ts';
import { getBusyDisabledToken } from '@core/ui/controls/busyDisabledState.ts';
import type { SelectionState } from '@core/selection/state.ts';
import type { ConversationToolbarUiRefs } from '@pages/chat/widgets/conversationtoolbar/types.ts';

interface ConversationSelectionDependencies {
    renderConversationList(): Promise<void>;
}

class ConversationSelectionManager {
    #dependencies: ConversationSelectionDependencies;
    #ui: ConversationToolbarUiRefs | null = null;
    readonly #selection: SelectionState;

    constructor(dependencies: ConversationSelectionDependencies, selection: SelectionState) {
        this.#dependencies = dependencies;
        this.#selection = selection;
    }

    bindUi(refs: ConversationToolbarUiRefs): void {
        this.#ui = refs;
    }

    isActive(): boolean {
        return this.#selection.isActive();
    }

    has(conversationId: string): boolean {
        return this.#selection.has(conversationId);
    }

    list(): readonly string[] {
        return this.#selection.list();
    }

    size(): number {
        return this.#selection.size();
    }

    clear(): void {
        this.#selection.clear();
    }

    activate(conversationId?: string): void {
        this.#setSelectionMode(true, conversationId);
    }

    deactivate(): void {
        this.#selection.clear();
        this.#setSelectionMode(false);
    }

    toggleConversation(conversationId: string): void {
        this.#selection.toggle(conversationId);
        this.#refreshUi(conversationId);
        this.#scheduleRender();
    }

    removeIds(ids: readonly string[]): void {
        this.#selection.removeMany(ids);
        this.#refreshUi();
    }

    #setSelectionMode(active: boolean, conversationId?: string): void {
        const ui = this.#requireUi();
        if (conversationId !== undefined && !this.#selection.has(conversationId)) this.#selection.toggle(conversationId);
        this.#selection.setActive(active);
        syncSelectionToolbarVisibility(
            {
                modeTarget: ui.conversationsList,
                toggleButton: ui.selectButton,
                batchActionsContainer: ui.batchActionsContainer,
                totalElements: [ui.totalConversationsLabel, ui.totalConversationsIcon],
                selectedElements: [ui.selectedCountLabel]
            },
            active
        );
        syncSelectionActionVisibility(ui.openArchivedButton, !active);
        this.#refreshUi(conversationId);
        this.#scheduleRender();
    }

    #scheduleRender(): void {
        this.#dependencies.renderConversationList().catch((error): void => {
            const runtimeError = ensureError(error);
            errorHandler.warn('ConversationSelectionManager', 'Failed to render conversation list after selection change', runtimeError);
        });
    }

    #refreshUi(conversationId?: string): void {
        const ui = this.#ui;
        if (!ui) {
            return;
        }
        const count = this.#selection.size();
        const hasSelection = count > 0;
        ui.selectedCountLabel.textContent = i18n.t('chat.toolbar.selectedCount', { count });
        this.#syncBatchActionButton(ui.batchArchiveButton, hasSelection);
        this.#syncBatchActionButton(ui.batchDeleteButton, hasSelection);
        this.#syncBatchActionButton(ui.batchCloneButton, hasSelection && !this.#selection.list().some(peopleThreadId));
        const row = conversationId === undefined ? undefined : Array.from(ui.conversationsList.children).find((element) => element instanceof HTMLElement && (element.dataset['peopleKey'] ?? element.dataset['id']) === conversationId);
        const control = row ? dom.resolve('button.conversation-info', row) : null;
        if (control instanceof HTMLElement) control.focus({ preventScroll: true });
    }

    #syncBatchActionButton(button: HTMLButtonElement, hasSelection: boolean): void {
        const isLoading = getBusyDisabledToken(button) !== null;
        button.disabled = isLoading || !hasSelection;
        syncSelectionActionVisibility(button, isLoading || hasSelection);
    }

    #requireUi(): ConversationToolbarUiRefs {
        if (!this.#ui) {
            throw new Error('ConversationSelectionManager UI is not bound');
        }
        return this.#ui;
    }
}

export { ConversationSelectionManager };
export type { ConversationSelectionDependencies };
