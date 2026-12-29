/* SoAI - Chat page current conversation state controller [frontend/assets/ts/pages/chat/controllers/page/renderer/currentConversationStateController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { syncHeaderSearchVisibility } from '@pages/chat/controllers/chatUiBehaviors.ts';
import { focusComposerBeforeRemovingDeleteControl } from '@pages/chat/controllers/page/renderer/ConversationMessageDomReconcileController.ts';
import { setConversationRenderCacheSignature } from '@pages/chat/state/ChatViewStateManager.ts';
import { requireClosestElement } from '@core/dom/attributes.ts';
import { i18n } from '@core/i18n/index.ts';
import { EMPTY_UI_HTML } from '@core/security/uiHtml.ts';
import { requestPresenceEnter } from '@core/animations/presence/public.ts';
import { renderContentImmediately, transitionContentElements } from '@core/animations/contentFadeTransition.ts';
import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { normalizeColor } from '@core/ui/colorToolkitBase.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { CHAT_SELECTORS, normalizeConversationId, normalizeMessageDomId, requireConversationId, resolveConversationDisplayTitleFromConversation, type Conversation } from '@features/chat/public.ts';
import type { ChatCurrentConversationRenderDependencies, ConversationRenderCache } from '@pages/chat/controllers/page/renderer/contracts.ts';
import { getEmptyStateHTML, initializeEmptyStateNav } from '@pages/chat/controllers/page/renderer/emptyState.ts';
import { getSelectedConversationErrorStateHTML } from '@pages/chat/controllers/page/renderer/selectedConversationState.ts';

type ConversationRenderViewState = ConversationRenderCache['viewState'];
type ConversationTitleRenderDependencies = Pick<ChatCurrentConversationRenderDependencies, 'conversationState' | 'viewState' | 'pageDom' | 'presentation'>;
const conversationTitleStates = new WeakMap<HTMLElement, { signature: string; rendered: boolean }>();

const resolveCurrentConversationKey = (host: Pick<ChatCurrentConversationRenderDependencies, 'conversationState'>, conversation: Conversation | null): string => {
    if (conversation) {
        return requireConversationId(conversation.id, 'Conversation');
    }
    const currentConversationId = host.conversationState.currentConversationId;
    if (typeof currentConversationId !== 'string') {
        return '';
    }
    const normalizedConversationId = normalizeConversationId(currentConversationId);
    return normalizedConversationId ? normalizedConversationId : '';
};

const syncConversationTitleIndicator = (host: ConversationTitleRenderDependencies, inputArguments: { titleElement: HTMLElement; selector: string; visible: boolean; iconName: IconName }): void => {
    const indicator = host.pageDom.optional(inputArguments.selector, inputArguments.titleElement);
    if (!(indicator instanceof HTMLElement)) {
        return;
    }
    host.pageDom.toggleClass(indicator, 'u-hidden', !inputArguments.visible);
    if (indicator.childNodes.length === 0) {
        host.pageDom.updateHtml(indicator, host.presentation.cachedIcon(inputArguments.iconName, { size: 14, strokeWidth: 1.7 }), { escape: false });
    }
};

const syncCurrentConversationTitleUi = (host: ConversationTitleRenderDependencies, conversation: Conversation | null): void => {
    const titleElement = host.pageDom.optional(CHAT_SELECTORS.CONVERSATION_TITLE);
    const titleInputElement = host.pageDom.optional(CHAT_SELECTORS.CONVERSATION_TITLE_INPUT);
    const saveButton = host.pageDom.optional('.conversation-title-save-btn');
    const cancelButton = host.pageDom.optional('.conversation-title-cancel-btn');
    const pageHeaderActions = host.pageDom.optional('.chat-header-overflow .page-actions__menu');
    const pageHeaderOverflowTrigger = host.pageDom.optional('.chat-header-overflow > .page-actions__trigger');
    const renameState = host.conversationState.conversationRenameState;
    const person = host.conversationState.peopleSession?.transcript.thread;
    const isEditing = Boolean(renameState && renameState.scope === 'header' && renameState.conversationId === (person ? 'people:' + person.id : host.conversationState.currentConversationId));
    const canFind = Boolean(person) || (conversation !== null && host.viewState.conversationRenderCache?.viewState === 'messages' && host.viewState.conversationRenderCache.conversationKey === conversation.id);
    const isFinding = canFind && !isEditing && host.viewState.conversationFindOpen;
    const findSlot = host.pageDom.optional('.conversation-find');
    const wasFinding = findSlot !== null && !findSlot.classList.contains('u-hidden');
    for (const button of host.pageDom.query('.conversation-find-open')) {
        button.toggleAttribute('disabled', !canFind || isEditing);
        button.setAttribute('aria-pressed', isFinding ? 'true' : 'false');
    }
    findSlot?.classList.toggle('u-hidden', !isFinding);
    syncHeaderSearchVisibility(host.pageDom);
    for (const control of host.pageDom.query('.chat-header-actions .page-actions__item:not(.configuration-toggle-btn, .export-btn, .chat-composer-overflow-action)')) {
        control.toggleAttribute('hidden', host.conversationState.peopleThreadId !== null);
    }
    const titleValue = person ? (person.title ?? person.username ?? i18n.t('chat.people.deletedAccount')) : conversation ? resolveConversationDisplayTitleFromConversation(conversation, i18n.t('chat.conversation.untitled')) : i18n.t('chat.conversation.newTitle');

    if (titleElement instanceof HTMLElement) {
        if (!isEditing && !isFinding && !wasFinding && titleElement.classList.contains('u-hidden')) {
            requestPresenceEnter(titleElement, false);
        }
        titleElement.classList.toggle('u-hidden', isEditing || isFinding);
        const titleSignature = JSON.stringify([resolveCurrentConversationKey(host, conversation), titleValue, conversation?.isAutomation === true, conversation?.isMessaging === true, conversation?.isArchived === true]);
        const previousTitleState = conversationTitleStates.get(titleElement);
        const titleState = { signature: titleSignature, rendered: false };
        const renderTitle = (): void => {
            const titleText = host.pageDom.optional('.conversation-title-text', titleElement);
            syncConversationTitleIndicator(host, { titleElement, selector: '.conversation-title-automation-indicator', visible: conversation?.isAutomation === true, iconName: 'clock' });
            syncConversationTitleIndicator(host, { titleElement, selector: '.conversation-title-messaging-indicator', visible: conversation?.isMessaging === true && conversation?.isAutomation !== true, iconName: 'send' });
            syncConversationTitleIndicator(host, { titleElement, selector: '.conversation-title-archive-indicator', visible: conversation?.isArchived === true, iconName: 'archive' });
            if (titleText instanceof HTMLElement) {
                host.pageDom.updateText(titleText, titleValue);
            } else {
                host.pageDom.updateText(titleElement, titleValue);
            }
            titleState.rendered = true;
        };
        if (previousTitleState?.signature !== titleSignature || isEditing || isFinding) {
            conversationTitleStates.set(titleElement, titleState);
            const transition = { elements: [titleElement], render: renderTitle, subtree: false, holdEmptyFrame: true };
            if (previousTitleState === undefined || isEditing || isFinding || isReducedAnimationScope(titleElement)) renderContentImmediately(transition);
            else transitionContentElements(transition);
        } else if (previousTitleState.rendered) {
            for (const indicator of host.pageDom.query('.conversation-title-automation-indicator, .conversation-title-messaging-indicator, .conversation-title-archive-indicator', titleElement)) {
                if (indicator.childNodes.length === 0) {
                    renderTitle();
                    break;
                }
            }
        }
    }
    if (titleInputElement instanceof HTMLInputElement) {
        titleInputElement.classList.toggle('u-hidden', !isEditing);
        const nextValue = isEditing && renameState ? renameState.draft : titleValue;
        if (titleInputElement.value !== nextValue && (!isEditing || titleInputElement.ownerDocument.activeElement !== titleInputElement)) titleInputElement.value = nextValue;
    }
    if (saveButton instanceof HTMLElement) {
        saveButton.classList.toggle('u-hidden', !isEditing);
    }
    if (cancelButton instanceof HTMLElement) {
        cancelButton.classList.toggle('u-hidden', !isEditing);
    }
    if (pageHeaderActions instanceof HTMLElement) {
        pageHeaderActions.classList.toggle('u-hidden', isEditing);
    }
    if (pageHeaderOverflowTrigger instanceof HTMLElement) {
        pageHeaderOverflowTrigger.classList.toggle('u-hidden', isEditing);
    }
};

const createConversationRenderCache = (inputArguments: { conversationKey: string; viewState: ConversationRenderViewState }): ConversationRenderCache => {
    return {
        conversationKey: inputArguments.conversationKey,
        viewState: inputArguments.viewState,
        domIdsInOrder: [],
        renderSignatureByDomId: new Map()
    };
};

const getOrCreateConversationRenderCache = (host: ChatCurrentConversationRenderDependencies, inputArguments: { conversationKey: string; viewState: ConversationRenderViewState }): ConversationRenderCache => {
    const existing = host.viewState.conversationRenderCache;
    if (existing && existing.conversationKey === inputArguments.conversationKey && existing.viewState === inputArguments.viewState) {
        return existing;
    }
    const next = createConversationRenderCache(inputArguments);
    host.viewState.conversationRenderCache = next;
    return next;
};

const replaceConversationRenderCacheIndex = (inputArguments: { cache: ConversationRenderCache; domIdsInOrder: string[]; signatures: ReadonlyMap<string, string> }): void => {
    inputArguments.cache.domIdsInOrder = [...inputArguments.domIdsInOrder];
    inputArguments.cache.renderSignatureByDomId.clear();
    for (const [domId, signature] of inputArguments.signatures.entries()) {
        inputArguments.cache.renderSignatureByDomId.set(domId, signature);
    }
};

const updateConversationRenderCacheEntry = (inputArguments: { cache: ConversationRenderCache | null; conversationId: string; messageDomId: string; signature: string }): void => {
    const normalizedConversationId = normalizeConversationId(inputArguments.conversationId);
    const normalizedMessageDomId = normalizeMessageDomId(inputArguments.messageDomId);
    if (!normalizedConversationId || !normalizedMessageDomId || !inputArguments.cache || inputArguments.cache.conversationKey !== normalizedConversationId) {
        return;
    }
    setConversationRenderCacheSignature({
        cache: inputArguments.cache,
        domId: normalizedMessageDomId,
        signature: inputArguments.signature
    });
};

const resolveRenderedCurrentConversationStatus = (container: Element): 'empty' | 'loading' | 'error' | null => {
    if (container.children.length === 0) {
        return 'loading';
    }
    if (container.children.length !== 1) {
        return null;
    }
    const child = container.firstElementChild;
    if (!(child instanceof HTMLElement) || !child.classList.contains('chat-page-empty-state')) {
        return null;
    }
    return child.getAttribute('data-state') === 'error' ? 'error' : 'empty';
};

const renderCurrentConversationStatusState = (host: ChatCurrentConversationRenderDependencies, inputArguments: { container: Element; previousCache: ConversationRenderCache | null; selectedConversationState: 'empty' | 'loading' | 'error'; conversationKey: string }): boolean => {
    const cacheMatches = inputArguments.previousCache !== null && inputArguments.previousCache.conversationKey === inputArguments.conversationKey && inputArguments.previousCache.viewState === inputArguments.selectedConversationState;
    const domMatches = resolveRenderedCurrentConversationStatus(inputArguments.container) === inputArguments.selectedConversationState;
    if (cacheMatches && domMatches) {
        return false;
    }
    if (inputArguments.selectedConversationState === 'loading' && domMatches) {
        host.viewState.conversationRenderCache = createConversationRenderCache({
            conversationKey: inputArguments.conversationKey,
            viewState: inputArguments.selectedConversationState
        });
        return false;
    }

    if (inputArguments.selectedConversationState === 'empty' && inputArguments.previousCache?.conversationKey === inputArguments.conversationKey) focusComposerBeforeRemovingDeleteControl(inputArguments.container);
    host.emptyState.dispose();
    host.viewState.conversationRenderCache = createConversationRenderCache({
        conversationKey: inputArguments.conversationKey,
        viewState: inputArguments.selectedConversationState
    });
    host.pageDom.updateHtml(inputArguments.container, inputArguments.selectedConversationState === 'empty' ? getEmptyStateHTML(host) : inputArguments.selectedConversationState === 'loading' ? EMPTY_UI_HTML : getSelectedConversationErrorStateHTML(host), { escape: false });
    if (inputArguments.selectedConversationState === 'empty') {
        initializeEmptyStateNav(host, inputArguments.container);
    }
    return true;
};

const finalizeCurrentConversationUi = (
    host: ChatCurrentConversationRenderDependencies,
    inputArguments: {
        container: Element;
        conversation: Conversation | null;
        conversationKey: string;
        contentUpdated: boolean;
        messagesCommitted: boolean;
    }
): void => {
    host.pageDom.setDataAttribute(inputArguments.container, 'currentConversationId', inputArguments.conversationKey);
    syncCurrentConversationColorAttribute(host, inputArguments.container, inputArguments.conversation);
    syncCurrentConversationTitleUi(host, inputArguments.conversation);
    if (inputArguments.conversation && inputArguments.messagesCommitted) {
        host.composerSurface.requireUi().restoreConversationScrollPosition();
    } else if (!inputArguments.conversation) {
        host.composerSurface.requireUi().setupScrollListener();
    }
    if (inputArguments.conversation && inputArguments.contentUpdated && host.composerSurface.requireUi().isAutoScrollEnabled()) {
        host.composerSurface.requireUi().scrollToBottom();
    }
    host.presentation.updateExportButtonVisibility();
};

const syncCurrentConversationColorAttribute = (host: ChatCurrentConversationRenderDependencies, container: Element, conversation: Conversation | null): void => {
    host.pageDom.setDataAttribute(requireClosestElement(container, '.chat-messages-area-shell', 'Conversation color'), 'conversationColor', conversation ? normalizeColor(conversation.color) : null);
};

export { createConversationRenderCache, finalizeCurrentConversationUi, getOrCreateConversationRenderCache, renderCurrentConversationStatusState, replaceConversationRenderCacheIndex, resolveCurrentConversationKey, syncCurrentConversationColorAttribute, syncCurrentConversationTitleUi, updateConversationRenderCacheEntry };
