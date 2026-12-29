/* SoAI - Chat page UI behaviors [frontend/assets/ts/pages/chat/controllers/chatUiBehaviors.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence } from '@core/animations/presence/public.ts';
import { measureUiViewport } from '@core/layout/elementGeometry.ts';
import { setBackDismissal } from '@core/backDismissal.ts';
import type { ChatUiStorage } from '@core/chat/protocols.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import { applyMcpToolsToggleButtonState, CHAT_SELECTORS, holdReadingPositionDuringReflow, isAgentModeRequiringTools, type Conversation } from '@features/chat/public.ts';
import { resolveConversationAuthorityLock } from '@core/chat/conversationAuthorityLock.ts';
import { CHAT_COMPOSER_ACTIONS_COLLAPSE_BREAKPOINT_PX, CHAT_DESKTOP_BREAKPOINT_PX } from '@pages/chat/contracts/constants.ts';
import { setupAutoSave, type ChatAutoSavePersistencePort, type TimerHost } from '@pages/chat/controllers/chatAutoSaveController.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { SidebarListReadiness } from '@pages/chat/controllers/chatpage/conversations/contracts.ts';
import { CHAT_SIDEBAR_PEEK_CLASS, ChatSidebarPeekController, setSidebarRevealed, syncSidebarHeaderToggle } from '@pages/chat/controllers/chatSidebarPeekController.ts';

const CHAT_INPUT_ACTIONS_COLLAPSED_CLASS = 'is-collapsed-into-header';
const CHAT_HEADER_OVERFLOW_COMPOSER_ACTIONS_CLASS = 'has-composer-actions';
const CHAT_REPOSITIONABLE_HEADER_ACTION_SELECTORS: readonly string[] = ['.header-favorite-btn:not(.chat-mobile-auxiliary-action)', '.tools-toggle-btn:not(.chat-mobile-auxiliary-action)', '.plan-bar-toggle-btn'];

interface UiBehaviorPresentationPort extends PageDomOwnerHost {
    getCachedIcon(name: IconName, options?: IconOptions): TrustedHtml;
    updatePageActionsMenuState(): void;
    getViewportWidth(): number;
    isMobileSidebarViewport(): boolean;
    hasOpenModals(): boolean;
}

interface UiBehaviorPersistencePort extends ChatAutoSavePersistencePort {
    getStorage: () => ChatUiStorage;
}

interface UiBehaviorConversationPort {
    getSidebarOpen(): boolean;
    collapseSidebarIfNarrowViewport(): void;
    setSidebarOpen(open: boolean): void;
    getShowFavoritesAtTop(): boolean;
    setShowFavoritesAtTop(show: boolean): void;
    getCurrentConversationId(): string | null;
    getConversationById(conversationId: string): Conversation | null;
    isConversationExecuting(conversationId: string): boolean;
    syncSidebarListVisibility(visible: boolean): Promise<SidebarListReadiness>;

    refreshConversationsUI(): void;
    toggleConversationFavoriteById(conversationId: string): void;

    getParameters: () => { widescreenMode?: boolean };
}

interface UiBehaviorLayoutPort {
    applySidebarState(): Promise<void>;
}

interface UiBehaviorHost {
    presentation: UiBehaviorPresentationPort;
    persistence: UiBehaviorPersistencePort;
    conversations: UiBehaviorConversationPort;
    layout: UiBehaviorLayoutPort;
    sidebarPeek: ChatSidebarPeekController;
}

type UiBehaviorSource = Omit<UiBehaviorHost, 'layout' | 'sidebarPeek'>;
interface HeaderActionHost {
    presentation: Pick<UiBehaviorPresentationPort, 'pageDom' | 'getCachedIcon'>;
    conversations: Pick<UiBehaviorConversationPort, 'getCurrentConversationId' | 'getConversationById' | 'isConversationExecuting'>;
}

const createChatUiBehaviorsHost = (source: UiBehaviorSource): UiBehaviorHost => {
    const host: UiBehaviorHost = {
        ...source,
        layout: { applySidebarState: () => applySidebarState(host) },
        sidebarPeek: new ChatSidebarPeekController({
            pageDom: source.presentation.pageDom,
            timers: source.persistence.timers,
            isSidebarOpen: () => source.conversations.getSidebarOpen(),
            isMobileSidebarViewport: () => source.presentation.isMobileSidebarViewport(),
            hasOpenModals: () => source.presentation.hasOpenModals(),
            syncSidebarListVisibility: (visible) => source.conversations.syncSidebarListVisibility(visible)
        })
    };
    return host;
};

const commitSidebarState = (host: UiBehaviorHost, sidebar: Element, open: boolean): void => {
    const { pageDom } = host.presentation;
    const mobile = host.presentation.isMobileSidebarViewport();
    setBackDismissal(sidebar, open && mobile ? host.conversations.collapseSidebarIfNarrowViewport : null);
    const keepsPeek = !open && !mobile && sidebar.classList.contains(CHAT_SIDEBAR_PEEK_CLASS);
    if (!keepsPeek) pageDom.toggleClass(sidebar, CHAT_SIDEBAR_PEEK_CLASS, false);
    setSidebarRevealed(sidebar, open || keepsPeek);
    const changed = sidebar.classList.contains('is-open') !== open;
    const messagesArea = changed ? pageDom.optional(CHAT_SELECTORS.MESSAGES_AREA) : null;
    const commitOpenState = (): void => pageDom.toggleClass(sidebar, 'is-open', open);
    if (messagesArea instanceof HTMLElement) holdReadingPositionDuringReflow(messagesArea, commitOpenState);
    else commitOpenState();
    if (open) syncSidebarHeaderToggle(pageDom, sidebar, mobile);
    if (changed) {
        const icon = host.presentation.getCachedIcon(open ? 'panel-left-visible' : 'panel-hidden', { size: 16, strokeWidth: 1.5 });
        for (const toggleBtn of pageDom.query(CHAT_SELECTORS.SIDEBAR_TOGGLE)) pageDom.updateHtml(toggleBtn, icon);
    }
    host.presentation.updatePageActionsMenuState();
    syncChatHeaderActionLayout(host);
};

const applySidebarState = async (host: UiBehaviorHost): Promise<void> => {
    const { pageDom } = host.presentation;
    const sidebar = pageDom.optional(CHAT_SELECTORS.SIDEBAR);
    if (!sidebar) return;
    const open = host.conversations.getSidebarOpen();
    const opening = open && !sidebar.classList.contains('is-open');
    if (opening) {
        syncSidebarHeaderToggle(pageDom, sidebar, host.presentation.isMobileSidebarViewport());
    } else {
        commitSidebarState(host, sidebar, open);
        if (sidebar.classList.contains(CHAT_SIDEBAR_PEEK_CLASS)) return;
    }
    try {
        const readiness = await host.conversations.syncSidebarListVisibility(open);
        if (opening && readiness.isCurrent() && host.conversations.getSidebarOpen() && pageDom.optional(CHAT_SELECTORS.SIDEBAR) === sidebar) commitSidebarState(host, sidebar, true);
    } catch (error) {
        errorHandler.warn('ChatPage', 'Failed to sync the conversation list with the sidebar state', ensureError(error));
    }
};

const resolveChatHeaderOverflowWrapper = (host: UiBehaviorHost): HTMLElement | null => {
    const overflowWrapper = host.presentation.pageDom.optional('.chat-header-overflow.page-actions');
    return overflowWrapper instanceof HTMLElement ? overflowWrapper : null;
};

const isChatHeaderActionsCollapsed = (host: UiBehaviorHost): boolean => {
    const overflowWrapper = resolveChatHeaderOverflowWrapper(host);
    return overflowWrapper?.classList.contains('page-actions--dropdown') === true;
};

const syncChatComposerCollapseState = (host: UiBehaviorHost): void => {
    const shouldCollapseIntoHeader = host.presentation.getViewportWidth() <= CHAT_COMPOSER_ACTIONS_COLLAPSE_BREAKPOINT_PX;
    const inputActions = host.presentation.pageDom.optional('.chat-input-actions');
    if (inputActions instanceof HTMLElement) {
        host.presentation.pageDom.toggleClass(inputActions, CHAT_INPUT_ACTIONS_COLLAPSED_CLASS, shouldCollapseIntoHeader);
    }
    const overflowWrapper = resolveChatHeaderOverflowWrapper(host);
    if (overflowWrapper instanceof HTMLElement) {
        host.presentation.pageDom.toggleClass(overflowWrapper, CHAT_HEADER_OVERFLOW_COMPOSER_ACTIONS_CLASS, shouldCollapseIntoHeader);
    }
};

const repositionChatHeaderActionToggles = (host: UiBehaviorHost): void => {
    const toggles: HTMLElement[] = [];
    for (const selector of CHAT_REPOSITIONABLE_HEADER_ACTION_SELECTORS) {
        const candidate = host.presentation.pageDom.optional(selector);
        if (candidate instanceof HTMLElement) toggles.push(candidate);
    }
    if (toggles.length === 0) return;

    const headerActions = host.presentation.pageDom.optional('.chat-header-actions');
    if (!(headerActions instanceof HTMLElement)) return;
    const overflowMenu = host.presentation.pageDom.optional('.chat-header-overflow .page-actions__menu');
    if (!(overflowMenu instanceof HTMLElement)) return;

    const collapsed = isChatHeaderActionsCollapsed(host);
    const container = collapsed ? overflowMenu : headerActions;
    const anchorCandidate = host.presentation.pageDom.optional(collapsed ? '.configuration-toggle-btn--dropdown' : '.configuration-toggle-btn:not(.configuration-toggle-btn--dropdown)', container);
    const anchor = anchorCandidate instanceof HTMLElement ? anchorCandidate : null;

    for (const toggle of toggles) {
        insertWithPresence(container, toggle, anchor);
    }
};

const syncHeaderSearchVisibility = (pageDom: PageDomOwnerHost['pageDom']): void => {
    const actions = pageDom.optional('.chat-header-actions');
    if (!(actions instanceof HTMLElement)) return;
    const finding = pageDom.optional('.conversation-find:not(.u-hidden)') !== null;
    pageDom.toggleClass(actions, 'u-hidden', finding && measureUiViewport(actions).width <= 640);
};

const syncChatHeaderActionLayout = (host: UiBehaviorHost): void => {
    syncHeaderSearchVisibility(host.presentation.pageDom);
    syncChatComposerCollapseState(host);
    repositionChatHeaderActionToggles(host);
};

const toggleFavoritesAtTop = (host: UiBehaviorHost): void => {
    const nextValue = !host.conversations.getShowFavoritesAtTop();
    host.conversations.setShowFavoritesAtTop(nextValue);
    host.persistence.getStorage().setChatShowFavoritesAtTop(nextValue);
    const btn = host.presentation.pageDom.optional('.favorite-toggle-btn');
    if (btn) {
        host.presentation.pageDom.toggleClass(btn, 'is-active', nextValue);
        host.presentation.pageDom.updateHtml(btn, host.presentation.getCachedIcon('star', { size: 16, strokeWidth: 1.5 }));
    }
    host.conversations.refreshConversationsUI();
    host.persistence.getStorageManager().saveState();
};

const updateHeaderFavoriteButton = (host: HeaderActionHost): void => {
    const conversationId = host.conversations.getCurrentConversationId();
    const conversation = conversationId ? host.conversations.getConversationById(conversationId) : null;
    const isFavorite = conversation ? conversation.isFavorite === true : false;
    for (const btn of host.presentation.pageDom.query('.header-favorite-btn')) {
        host.presentation.pageDom.toggleClass(btn, 'is-active', isFavorite);
        host.presentation.pageDom.updateAttribute(btn, 'aria-pressed', isFavorite ? 'true' : 'false');
        const iconContainer = host.presentation.pageDom.optional('.chat-action-icon', btn);
        if (iconContainer) {
            host.presentation.pageDom.updateHtml(iconContainer, host.presentation.getCachedIcon('star', { size: 16, strokeWidth: 1.5 }));
        } else {
            host.presentation.pageDom.updateHtml(btn, host.presentation.getCachedIcon('star', { size: 16, strokeWidth: 1.5 }));
        }
    }
};

const updateHeaderToolsToggleButton = (host: HeaderActionHost): void => {
    const conversationId = host.conversations.getCurrentConversationId();
    const conversation = conversationId ? host.conversations.getConversationById(conversationId) : null;
    const modelSettings = conversation?.modelSettings;
    const toolsEnabled = modelSettings?.mcp?.toolsEnabled === true;
    const modeRequiresTools = isAgentModeRequiringTools(modelSettings);
    const conversationExecuting = conversationId ? host.conversations.isConversationExecuting(conversationId) : false;
    const authorityLock = resolveConversationAuthorityLock(conversation);
    for (const btn of host.presentation.pageDom.query(CHAT_SELECTORS.TOOLS_TOGGLE_BTN)) {
        applyMcpToolsToggleButtonState(btn, { toolsEnabled, modeRequiresTools, conversationExecuting, authorityLock });
    }
};

const applyWidescreenMode = (host: UiBehaviorHost): void => {
    const messagesArea = host.presentation.pageDom.optional(CHAT_SELECTORS.MESSAGES_AREA);
    if (!messagesArea) {
        return;
    }
    const viewportWidth = host.presentation.getViewportWidth();
    const isViewportForcedWidescreen = Number.isFinite(viewportWidth) ? viewportWidth < CHAT_DESKTOP_BREAKPOINT_PX : false;
    const shouldEnable = isViewportForcedWidescreen ? true : Boolean(host.conversations.getParameters().widescreenMode);
    host.presentation.pageDom.toggleClass(messagesArea, 'widescreen-mode', shouldEnable);
};

export { setupAutoSave, applySidebarState, createChatUiBehaviorsHost, syncHeaderSearchVisibility, syncChatHeaderActionLayout, toggleFavoritesAtTop, updateHeaderFavoriteButton, updateHeaderToolsToggleButton, applyWidescreenMode };
export type { UiBehaviorHost, TimerHost };
export interface ChatUiBehaviorsOwner {
    uiBehaviors: UiBehaviorHost;
}
