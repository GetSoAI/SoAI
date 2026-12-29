/* SoAI - Chat sidebar bounded conversation presentation [frontend/assets/ts/pages/chat/controllers/page/renderer/ConversationListPresentationController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { parseConversationId } from '@core/chat/conversationIdentifier.ts';
import { BoundedCollectionRenderer, type BoundedCollectionCommitContext } from '@core/data/boundedcollectionrenderer/public.ts';
import { createHtmlFragment } from '@core/dom/html.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { i18n } from '@core/i18n/index.ts';
import { arraysEqual } from '@core/primitives/equality.ts';
import { createDeferred } from '@core/runtime/deferred.ts';
import { EMPTY_UI_HTML } from '@core/security/uiHtml.ts';
import { renderEmptyState } from '@core/ui/emptyState.ts';
import { CHAT_SELECTORS } from '@features/chat/public.ts';
import { resolveSidebarConversationOrder, resolveSidebarPeopleOrder } from '@pages/chat/controllers/page/conversationListOrderingController.ts';
import { buildConversationTitleEditorHtml, renderConversationListRow, resolveConversationListRow, type ConversationListRowPresentation } from '@pages/chat/controllers/page/renderer/conversationList.ts';
import { readConversationListScrollState, resolveConversationListScrollAnchor, writeConversationListScrollState, type ConversationListScrollState } from '@pages/chat/controllers/page/renderer/conversationListScrollState.ts';
import type { ChatConversationListRenderDependencies } from '@pages/chat/controllers/page/renderer/contracts.ts';
import type { SidebarListReadiness } from '@pages/chat/controllers/chatpage/conversations/contracts.ts';

interface PendingRender {
    reject(error: Error): void;
    resolve(): void;
}

interface StagedPresentation {
    ids: readonly string[];
    signatures: ReadonlyMap<string, string>;
    consumedStoredScrollState: boolean;
}

const CONVERSATION_LIST_STRIPE_OFFSET_CLASS = 'conversations-list--stripe-offset';

class ConversationListPresentationController {
    readonly #host: ChatConversationListRenderDependencies;
    readonly #renderer: BoundedCollectionRenderer<ConversationListRowPresentation>;
    readonly #pendingRenders = new Set<PendingRender>();
    #committedIds: readonly string[] = [];
    #committedSignatures: ReadonlyMap<string, string> = new Map();
    #criteriaSignature = '';
    #stagedPresentation: StagedPresentation | null = null;
    #committedContainer: HTMLElement | null = null;
    #searchEmptyStateElement: HTMLElement | null = null;
    #activeRender: Promise<void> | null = null;
    #visible = false;
    #pendingWhileHidden = true;
    #visibilityGeneration = 0;
    #invalidated = true;
    #surfaceSuspended = false;
    #disposed = false;
    #storedScrollState: ConversationListScrollState | null;
    #scrollContainer: HTMLElement | null = null;
    readonly #scrollListener = (): void => this.#persistScrollPosition();

    constructor(host: ChatConversationListRenderDependencies) {
        this.#host = host;
        this.#storedScrollState = readConversationListScrollState();
        this.#renderer = new BoundedCollectionRenderer({
            resolveContainer: () => this.#resolveContainer(),
            resolveEmptyState: () => this.#resolveEmptyState(),
            resolveItemIdentifier: (element) => element.dataset['peopleKey'] ?? element.dataset['id'] ?? null,
            renderItem: (presentation) => this.#renderRow(presentation),
            patchMountedItems: true,
            loadingLabel: () => i18n.t('chat.conversation.loadingMore'),
            onCommit: (context) => this.#commitPresentation(context),
            onError: (error) => this.#handleFailure(error)
        });
    }

    async render(): Promise<void> {
        if (this.#disposed || !this.#visible) {
            this.#pendingWhileHidden = true;
            return;
        }
        const conversations = resolveSidebarConversationOrder(this.#host);
        const lookup = new Map<string, ConversationListRowPresentation>();
        const signatures = new Map<string, string>();
        const hidePeople = this.#host.settings.parameters.hidePeopleConversations === true;
        for (const row of resolveSidebarPeopleOrder(this.#host)) {
            const titleEditorHtml = buildConversationTitleEditorHtml(this.#host, row.key);
            const isSelected = !!row.threadId && this.#host.conversationToolbarSession.isConversationSelected(row.key);
            const signature = JSON.stringify([row, isSelected, Boolean(titleEditorHtml)]);
            const item = {
                id: row.key,
                isSelected,
                color: row.color ?? null,
                isFavorite: row.favorite === true,
                colorTitle: this.#host.presentation.conversationColorLabel(row.color ?? null) ?? undefined,
                titleHtml: this.#host.pageContext.sanitizer.html(row.title),
                titleLabel: row.title + ' · ' + row.subtitle,
                dateLabel: '',
                messageLabel: this.#host.pageContext.sanitizer.html(row.subtitle),
                people: { thread: Boolean(row.threadId) }
            };
            lookup.set(row.key, { item: titleEditorHtml ? { ...item, isRenaming: true, titleEditorHtml } : item, signature });
            signatures.set(row.key, signature);
        }
        for (const conversation of conversations) {
            const presentation = resolveConversationListRow(this.#host, conversation);
            lookup.set(conversation.id, presentation);
            signatures.set(conversation.id, presentation.signature);
        }
        const favorites: string[] = [];
        const regular: string[] = [];
        for (const [id, { item }] of lookup) {
            if (this.#host.viewState.showFavoritesAtTop && item.isFavorite) favorites.push(id);
            else regular.push(id);
        }
        const ids = favorites.concat(regular);
        const activeActionsId = this.#host.viewState.activeColorPickerConversationId;
        if (activeActionsId !== null && (!ids.includes(activeActionsId) || this.#host.conversationState.conversationRenameState !== null || this.#resolveContainer()?.classList.contains('selection-mode'))) this.#host.presentation.hideConversationColorPicker();
        const dirtyIds = new Set<string>();
        for (const identifier of ids) {
            if (this.#invalidated || this.#committedSignatures.get(identifier) !== signatures.get(identifier)) dirtyIds.add(identifier);
        }
        const criteriaSignature = `${this.#host.viewState.searchQueryLower}|${parseConversationId(this.#host.viewState.searchQuery) ?? ''}|${this.#host.viewState.showFavoritesAtTop ? '1' : '0'}|${this.#host.settings.parameters.hideAutomationRuns === true ? '1' : '0'}|${this.#host.settings.parameters.hideMessagingConversations === true ? '1' : '0'}|${hidePeople ? '1' : '0'}`;
        const resetScroll = criteriaSignature !== this.#criteriaSignature;
        const orderChanged = !arraysEqual(ids, this.#committedIds);
        const container = this.#resolveContainer();
        const surfaceChanged = container !== this.#committedContainer;
        if (container !== null) this.#syncActiveRows(container);
        this.#pendingWhileHidden = false;
        this.#updateEmptyState(ids.length === 0 && this.#host.viewState.searchQueryLower.length > 0);
        if (!this.#invalidated && !this.#surfaceSuspended && !resetScroll && !orderChanged && !surfaceChanged && dirtyIds.size === 0) return;
        this.#criteriaSignature = criteriaSignature;
        const restoreViewportAnchor = resolveConversationListScrollAnchor(this.#storedScrollState, ids);
        this.#stagedPresentation = { ids, signatures, consumedStoredScrollState: this.#storedScrollState !== null };
        const completion = createDeferred<void>();
        this.#pendingRenders.add(completion);
        this.#activeRender = completion.promise;
        this.#renderer.update({ ids, lookup, dirtyIds: [...dirtyIds], resetScroll, restoreViewportAnchor: restoreViewportAnchor ?? undefined });
        await completion.promise;
    }

    async syncVisibility(visible: boolean): Promise<SidebarListReadiness> {
        if (this.#disposed) return { isCurrent: () => false };
        if (this.#visible !== visible) {
            this.#visible = visible;
            this.#visibilityGeneration += 1;
        }
        const generation = this.#visibilityGeneration;
        if (!visible) {
            this.#host.presentation.hideConversationColorPicker();
            this.#persistScrollPosition();
            this.#detachScrollListener();
            this.#pendingWhileHidden = true;
            this.#surfaceSuspended = true;
            this.#renderer.suspendSurface();
            this.#settlePending();
            return { isCurrent: () => false };
        }
        if (this.#pendingWhileHidden) await this.render();
        else if (this.#activeRender !== null) await this.#activeRender;
        return { isCurrent: () => !this.#disposed && this.#visible && generation === this.#visibilityGeneration };
    }

    invalidate(): void {
        this.#invalidated = true;
        this.#pendingWhileHidden = true;
    }

    async revealConversation(conversationId: string): Promise<boolean> {
        await this.render();
        if (this.#disposed || !this.#visible) return false;
        return await this.#renderer.reveal(conversationId);
    }

    dispose(): void {
        if (this.#disposed) return;
        this.#host.presentation.hideConversationColorPicker();
        this.#disposed = true;
        this.#persistScrollPosition();
        this.#detachScrollListener();
        this.#renderer.dispose();
        this.#settlePending();
        this.#stagedPresentation = null;
        this.#committedIds = [];
        this.#committedSignatures = new Map();
        this.#committedContainer = null;
        this.#searchEmptyStateElement = null;
        this.#activeRender = null;
    }

    #resolveContainer(): HTMLElement | null {
        const container = this.#host.pageDom.optional(CHAT_SELECTORS.CONVERSATIONS_LIST);
        return container instanceof HTMLElement ? container : null;
    }

    #resolveEmptyState(): HTMLElement | null {
        if (this.#host.viewState.searchQueryLower.length === 0) return null;
        return this.#resolveEmptyStateElement();
    }

    #resolveEmptyStateElement(): HTMLElement | null {
        const emptyState = this.#host.pageDom.optional(CHAT_SELECTORS.CONVERSATIONS_LIST_EMPTY);
        return emptyState instanceof HTMLElement && emptyState !== this.#resolveContainer() ? emptyState : null;
    }

    #renderRow(presentation: ConversationListRowPresentation): HTMLElement {
        const container = this.#resolveContainer();
        if (container === null) throw new Error('Conversation list rendering surface is unavailable');
        const fragment = createHtmlFragment({ documentRef: container.ownerDocument, html: renderConversationListRow(this.#host, presentation), context: container });
        if (fragment.childElementCount !== 1 || !(fragment.firstElementChild instanceof HTMLElement)) throw new Error(`Conversation row markup must contain exactly one element for ${presentation.item.id}`);
        const row = fragment.firstElementChild;
        const picker = this.#host.viewState.activeColorPickerElement;
        if (presentation.item.id === this.#host.viewState.activeColorPickerConversationId && picker !== null) {
            const copy = picker.cloneNode(true);
            if (!(copy instanceof HTMLElement)) throw new Error('Conversation action layer must be an element');
            const color = dom.resolve('select[data-action="select-conversation-color"]', copy);
            if (color instanceof HTMLSelectElement) {
                const value = (presentation.item.color ?? '').toLowerCase();
                for (const option of color.options) option.defaultSelected = option.value.toLowerCase() === value;
            }
            const favorite = dom.resolve('[data-action="toggle-conversation-favorite"]', copy);
            if (favorite instanceof HTMLButtonElement) {
                const label = presentation.item.isFavorite ? i18n.t('chat.colors.removeFavorite') : i18n.t('chat.colors.favorite');
                favorite.classList.toggle('ui-variant-danger', presentation.item.isFavorite === true);
                favorite.classList.toggle('ui-variant-neutral', presentation.item.isFavorite !== true);
                favorite.setAttribute('aria-pressed', String(presentation.item.isFavorite === true));
                favorite.setAttribute('aria-label', label);
                setTooltipText(favorite, label);
                const text = dom.resolve('[data-button-text]', favorite);
                if (text) text.textContent = label;
            }
            const exportButton = dom.resolve('button[data-action="chat:export-conversation-item"]', copy);
            if (exportButton instanceof HTMLButtonElement) exportButton.disabled = this.#host.conversationView.isExecuting(presentation.item.id);
            const deleteButton = dom.resolve('button[data-action="chat:delete-conversation"]', copy);
            if (deleteButton instanceof HTMLButtonElement) deleteButton.disabled = presentation.item.deleteDisabled === true;
            const actions = dom.resolve('.conversation-item-actions', row);
            if (!(actions instanceof HTMLElement)) throw new Error('Conversation actions are required');
            actions.classList.add('page-actions--dropdown');
            actions.append(copy);
            dom.resolve('.color-picker-trigger', row)?.setAttribute('aria-expanded', 'true');
        }
        return row;
    }

    #updateEmptyState(showSearchEmptyState: boolean): void {
        const emptyState = this.#resolveEmptyStateElement();
        if (showSearchEmptyState && emptyState !== null) {
            if (emptyState !== this.#searchEmptyStateElement) this.#host.pageDom.updateHtml(emptyState, renderEmptyState({ title: i18n.t('chat.search.noResults'), className: 'ui-empty-state--simple' }), { escape: false });
            this.#searchEmptyStateElement = emptyState;
            return;
        }
        if (this.#searchEmptyStateElement === null) return;
        this.#host.pageDom.updateHtml(this.#searchEmptyStateElement, EMPTY_UI_HTML);
        this.#host.pageDom.toggleClass(this.#searchEmptyStateElement, 'u-hidden', true);
        this.#searchEmptyStateElement = null;
    }

    #commitPresentation(context: BoundedCollectionCommitContext): void {
        const container = context.container;
        this.#syncActiveRows(container);
        if (this.#host.viewState.activeColorPickerConversationId !== null) {
            const row = Array.from(container.children).find((element) => element instanceof HTMLElement && (element.dataset['peopleKey'] ?? element.dataset['id']) === this.#host.viewState.activeColorPickerConversationId);
            const picker = row ? dom.resolve('[data-conversation-actions]', row) : null;
            if (picker instanceof HTMLElement) {
                this.#host.viewState.activeColorPickerElement = picker;
                this.#host.viewState.activeColorPickerManager?.updateDropdownState();
            } else this.#host.presentation.hideConversationColorPicker();
        }
        this.#committedContainer = container;
        this.#surfaceSuspended = false;
        this.#host.pageDom.toggleClass(container, CONVERSATION_LIST_STRIPE_OFFSET_CLASS, Math.max(0, context.totalCount - context.rangeEnd) % 2 === 1);
        if (this.#stagedPresentation !== null) {
            this.#committedIds = this.#stagedPresentation.ids;
            this.#committedSignatures = this.#stagedPresentation.signatures;
            if (this.#stagedPresentation.consumedStoredScrollState) this.#storedScrollState = null;
            this.#stagedPresentation = null;
            this.#invalidated = false;
        }
        this.#attachScrollListener(container);
        this.#settlePending();
    }

    #syncActiveRows(container: HTMLElement): void {
        for (const row of container.children) {
            if (row instanceof HTMLElement && row.classList.contains('conversation-item')) {
                const state = this.#host.conversationState;
                row.classList.toggle('is-active', state.peopleThreadId ? row.dataset['peopleKey'] === 'people:' + state.peopleThreadId : row.dataset['id'] === state.currentConversationId);
            }
        }
    }

    #attachScrollListener(container: HTMLElement): void {
        if (this.#scrollContainer === container) return;
        this.#detachScrollListener();
        container.addEventListener('scroll', this.#scrollListener, { passive: true });
        this.#scrollContainer = container;
    }

    #detachScrollListener(): void {
        if (this.#scrollContainer === null) return;
        this.#scrollContainer.removeEventListener('scroll', this.#scrollListener);
        this.#scrollContainer = null;
    }

    #persistScrollPosition(): void {
        if (this.#scrollContainer === null || this.#committedIds.length === 0) return;
        writeConversationListScrollState(this.#scrollContainer, this.#committedIds);
    }

    #handleFailure(error: Error): void {
        this.#stagedPresentation = null;
        this.#invalidated = true;
        this.#pendingWhileHidden = true;
        if (this.#pendingRenders.size === 0) errorHandler.error('ConversationListPresentationController', 'Conversation list pagination failed', error);
        for (const pending of this.#pendingRenders) pending.reject(error);
        this.#pendingRenders.clear();
        this.#activeRender = null;
    }

    #settlePending(): void {
        for (const pending of this.#pendingRenders) pending.resolve();
        this.#pendingRenders.clear();
        this.#activeRender = null;
    }
}

export { ConversationListPresentationController };
