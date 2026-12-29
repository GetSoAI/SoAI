/* SoAI - Shared chat model-control interaction ownership [frontend/assets/ts/pages/chat/controllers/chatmodelcontrol/ChatModelControlController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { PeopleMenuController, type PeopleMenuHost, type PeopleMenuState } from '@pages/chat/controllers/chatmodelcontrol/PeopleMenuController.ts';
import { hasDataActionElement } from '@core/dom/dataAction.ts';
import { dom } from '@core/dom/dom.ts';
import { MODELS_ACTION_DOWNLOAD_MODEL } from '@core/models/pageActions.ts';
import { windowIdentity } from '@core/runtime/windowIdentity.ts';
import { isChatSelectableModel } from '@core/models/chatModelAvailability.ts';
import type { SanitizerApi } from '@core/pagecontext/public.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import type { ModelData } from '@core/types/modelTypes.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import { CHAT_COMPARISON_MAX_EFFECTIVE_MODELS } from '@core/chat/comparisonModels.ts';
import { CHAT_ACTIONS, type Conversation } from '@features/chat/public.ts';
import { CHAT_MODEL_CONTROL_ACTION_ADD_MODEL, CHAT_MODEL_CONTROL_ACTION_REMOVE_MODEL, CHAT_MODEL_CONTROL_ACTION_SELECT_MODEL, CHAT_MODEL_CONTROL_ACTION_TOGGLE_MENU, type ModelControlMenuOpenState, type ModelControlScope } from '@pages/chat/controllers/chatmodelcontrol/ChatModelControlWidget.ts';
import { parseChatModelControlSlotIndex, requireChatModelControlScopeFromRoot, resolveClosestChatModelControlRoot } from '@pages/chat/controllers/chatmodelcontrol/chatModelControlDomController.ts';
import { ChatModelControlRenderController } from '@pages/chat/controllers/chatmodelcontrol/ChatModelControlRenderController.ts';
import { applyChatModelMenuSearchInput, CHAT_MODEL_MENU_SEARCH_INPUT_SELECTOR } from '@pages/chat/controllers/chatmodelcontrol/ChatModelControlMenuSearchWidget.ts';
import { resolveNextComparisonModelId, type EffectiveModels } from '@pages/chat/controllers/chatmodelcontrol/chatModelControlStateManager.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';
import { toTrimmedStringOrNull } from '@core/normalize.ts';

type ModelControlHost = PageDomOwnerHost & {
    people?: PeopleMenuHost;
    pageContext: { sanitizer: SanitizerApi };
    getCachedIcon(name: IconName, options?: IconOptions): TrustedHtml;
    models: ModelData[];
    modelIndex: Map<string, ModelData>;
    modelStreamHasPayload: boolean;
    recipientName?(): string | null;
    hasSelectableModels(): boolean;
    getCurrentConversation(): Conversation | null;
    navigateWithQuery(page: string, query: Record<string, string>): void;
    isConversationExecuting(conversationId: string): boolean;
    isModelSelectionLocked(): boolean;
    resolveChatModelControlRoots(): HTMLElement[];
    resolveModelControlOverlayBoundary(): HTMLElement | null;
    resolveEffectiveModels(): EffectiveModels;
    applyEffectiveModels(models: EffectiveModels): Promise<void>;
    updateModelUI(): void;
};

export class ChatModelControlController {
    readonly #people: PeopleMenuController | null;
    readonly #host: ModelControlHost;
    readonly #renderController: ChatModelControlRenderController;
    #openMenu: ModelControlMenuOpenState = null;
    #recipientMenu: HTMLElement | null = null;
    #menuSearchQuery = '';
    #selectionPending = false;
    #disposed = false;

    constructor(host: ModelControlHost) {
        this.#people = host.people ? new PeopleMenuController(host.people, () => this.#render()) : null;
        this.#host = host;
        this.#renderController = new ChatModelControlRenderController(host, { close: () => this.#close(), back: () => this.#people?.back() });
    }

    render(): void {
        this.#render();
    }

    #render(): void {
        if (this.#disposed) return;
        this.#people?.prefetch();
        this.#openMenu = this.#renderController.render(this.#openMenu, this.#menuSearchQuery, this.#people?.available() === true);
        this.#resetSearchWhenClosed();
        const menu = this.#renderController.openMenuElement();
        if (menu === this.#recipientMenu) return;
        this.#recipientMenu = menu;
        this.#people?.close();
        if (this.#openMenu?.recipients) {
            this.#openMenu.recipients = null;
            this.render();
        } else if (menu) this.#openRecipients(menu);
    }

    #openRecipients(menu: HTMLElement): void {
        const state = this.#openMenu;
        if (!this.#people || !state || state.scope === 'configuration' || state.slotIndex !== 0) return;
        this.#people.open({
            menu,
            render: (recipients: PeopleMenuState | null, query?: string): void => {
                if (state !== this.#openMenu || this.#disposed) return;
                state.recipients = recipients;
                if (query !== undefined) {
                    this.#menuSearchQuery = query;
                    const input = dom.resolve(CHAT_MODEL_MENU_SEARCH_INPUT_SELECTOR, menu);
                    if (input instanceof HTMLInputElement) input.value = query;
                }
                this.render();
            },
            transition: (view, commit) => {
                if (state !== this.#openMenu || this.#disposed) return;
                this.#renderController.transitionMenuView(view, () => {
                    if (state === this.#openMenu && !this.#disposed) commit();
                });
            }
        });
    }

    closeMenu(): void {
        this.#close();
    }

    #close(): void {
        this.#menuSearchQuery = '';
        if (this.#disposed || this.#openMenu === null) return;
        this.#openMenu = null;
        this.render();
    }

    dispose(): void {
        if (this.#disposed) return;
        this.#people?.dispose();
        this.#disposed = true;
        this.#openMenu = null;
        this.#menuSearchQuery = '';
        this.#renderController.dispose();
    }

    handleAction(actionElement: HTMLElement): Promise<void> | void {
        if (this.#disposed || !hasDataActionElement(actionElement) || this.#selectionPending || this.#host.isModelSelectionLocked()) {
            return;
        }
        if (actionElement.dataset.action === CHAT_ACTIONS.MODEL_CONTROL_RECIPIENT) {
            return this.#people?.activate(actionElement, this.#menuSearchQuery, () => this.closeMenu());
        }
        this.#people?.supersede();
        const action = actionElement.dataset.action;
        if (action === CHAT_MODEL_CONTROL_ACTION_TOGGLE_MENU) {
            this.#handleToggleMenu(actionElement);
            return;
        }
        if (action === CHAT_MODEL_CONTROL_ACTION_SELECT_MODEL) {
            return this.#handleSelectModel(actionElement);
        }
        if (action === CHAT_MODEL_CONTROL_ACTION_ADD_MODEL) {
            return this.#handleAddModel(actionElement);
        }
        if (action === CHAT_MODEL_CONTROL_ACTION_REMOVE_MODEL) {
            return this.#handleRemoveModel(actionElement);
        }
    }

    handleSearchInput(input: HTMLInputElement): void {
        if (this.#disposed) return;
        if (!input.matches(CHAT_MODEL_MENU_SEARCH_INPUT_SELECTOR)) {
            throw new Error('Chat model control search requires the menu search input');
        }
        if (this.#openMenu === null) {
            throw new Error('Chat model control search requires an open menu');
        }
        this.#menuSearchQuery = applyChatModelMenuSearchInput(input);
        this.#people?.search(this.#menuSearchQuery);
    }

    #handleToggleMenu(actionElement: HTMLElement): void {
        if (actionElement.getAttribute('aria-disabled') === 'true' || actionElement.getAttribute('data-toggle-disabled') === 'true') {
            return;
        }
        const scope = this.#requireActionScope(actionElement);
        const slotIndex = parseChatModelControlSlotIndex(actionElement);
        const existing = this.#openMenu;
        if (existing && existing.scope === scope && existing.slotIndex === slotIndex) {
            this.#openMenu = null;
            this.#menuSearchQuery = '';
        } else {
            if (!existing || existing.scope !== scope || existing.slotIndex !== slotIndex) {
                this.#menuSearchQuery = '';
            }
            this.#openMenu = { scope, slotIndex };
        }
        this.render();
    }

    async #handleSelectModel(actionElement: HTMLElement): Promise<void> {
        if (this.#renderController.isCurrentConversationExecuting()) {
            return;
        }
        const nextModelId = toTrimmedStringOrNull(actionElement.getAttribute('data-model-id'));
        if (!nextModelId) {
            throw new Error('Chat model selection requires a model id');
        }
        const model = this.#host.modelIndex.get(nextModelId);
        if (!model || !isChatSelectableModel(model)) {
            return;
        }
        const slotIndex = parseChatModelControlSlotIndex(actionElement);
        this.#requireActionScope(actionElement);
        const effective = this.#host.resolveEffectiveModels();
        if (slotIndex > 0 && this.#host.getCurrentConversation() === null) {
            return;
        }
        const next = { primary: effective.primary, comparison: [...effective.comparison] };
        if (slotIndex === 0) {
            next.primary = nextModelId;
        } else {
            const comparisonIndex = slotIndex - 1;
            if (comparisonIndex < 0 || comparisonIndex >= next.comparison.length) {
                throw new Error('Chat model slot index is out of range');
            }
            next.comparison[comparisonIndex] = nextModelId;
        }
        await this.#applyModels(next, null);
    }

    async selectPrimaryModel(modelId: string): Promise<boolean> {
        this.#people?.supersede();
        if (this.#disposed) return false;
        const model = this.#host.modelIndex.get(modelId);
        if (!model || !isChatSelectableModel(model) || this.#host.isModelSelectionLocked()) {
            return false;
        }
        return await this.#applyModels({ primary: modelId, comparison: [] }, null);
    }

    async #handleAddModel(actionElement: HTMLElement): Promise<void> {
        const host = this.#host;
        if (!host.hasSelectableModels()) {
            if (windowIdentity.isDetachedContext()) return;
            this.#openMenu = null;
            this.#menuSearchQuery = '';
            this.render();
            host.navigateWithQuery('models', { action: MODELS_ACTION_DOWNLOAD_MODEL });
            return;
        }
        if (this.#renderController.isCurrentConversationExecuting()) {
            return;
        }
        if (host.getCurrentConversation() === null) {
            return;
        }
        const effective = host.resolveEffectiveModels();
        const effectiveSlotCount = 1 + effective.comparison.length;
        const primary = toTrimmedStringOrNull(effective.primary);
        if (!primary || effectiveSlotCount >= CHAT_COMPARISON_MAX_EFFECTIVE_MODELS) {
            return;
        }
        const nextModelId = resolveNextComparisonModelId({ models: host.models, primary, comparison: effective.comparison });
        const scope = this.#requireActionScope(actionElement);
        await this.#applyModels({ primary, comparison: [...effective.comparison, nextModelId] }, { scope, slotIndex: effectiveSlotCount });
        this.#renderController.scrollScopeToInlineEnd(scope);
    }

    async #handleRemoveModel(actionElement: HTMLElement): Promise<void> {
        if (this.#renderController.isCurrentConversationExecuting()) {
            return;
        }
        if (this.#host.getCurrentConversation() === null) {
            return;
        }
        const slotIndex = parseChatModelControlSlotIndex(actionElement);
        const scope = this.#requireActionScope(actionElement);
        const effective = this.#host.resolveEffectiveModels();
        const primary = toTrimmedStringOrNull(effective.primary);
        if (!primary) {
            return;
        }
        let nextModels: EffectiveModels;
        if (slotIndex === 0) {
            const nextPrimary = toTrimmedStringOrNull(effective.comparison[0] ?? null);
            if (!nextPrimary) {
                return;
            }
            nextModels = { primary: nextPrimary, comparison: effective.comparison.slice(1) };
        } else {
            const comparisonIndex = slotIndex - 1;
            if (comparisonIndex < 0 || comparisonIndex >= effective.comparison.length) {
                throw new Error('Chat model slot index is out of range');
            }
            nextModels = { primary, comparison: effective.comparison.filter((_modelId, index) => index !== comparisonIndex) };
        }
        const preserveInlineEnd = effective.comparison.length > 1 && this.#renderController.isScopeAtInlineEnd(scope);
        await this.#applyModels(nextModels, null);
        if (preserveInlineEnd) this.#renderController.scrollScopeToInlineEnd(scope);
    }

    async #applyModels(models: EffectiveModels, openMenu: ModelControlMenuOpenState): Promise<boolean> {
        if (this.#selectionPending || this.#host.isModelSelectionLocked() || this.#renderController.isCurrentConversationExecuting()) return false;
        this.#selectionPending = true;
        const conversationId = this.#host.getCurrentConversation()?.id ?? null;
        try {
            await this.#host.applyEffectiveModels(models);
            if (this.#disposed) return true;
            this.#openMenu = (this.#host.getCurrentConversation()?.id ?? null) === conversationId ? openMenu : null;
            this.#menuSearchQuery = '';
            this.render();
            this.#host.updateModelUI();
            return true;
        } finally {
            this.#selectionPending = false;
        }
    }

    #resetSearchWhenClosed(): void {
        if (this.#openMenu === null) this.#menuSearchQuery = '';
    }

    #requireActionScope(actionElement: HTMLElement): ModelControlScope {
        const root = resolveClosestChatModelControlRoot(actionElement);
        if (root === null) {
            throw new Error('Chat model control action requires a control root');
        }
        return requireChatModelControlScopeFromRoot(root);
    }
}
