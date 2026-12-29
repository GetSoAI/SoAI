/* SoAI - Chat conversation visual transition ownership [frontend/assets/ts/features/chat/chatuimanager/conversationTransition.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { isAbortError, raceWithAbortSignal, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { dom } from '@core/dom/dom.ts';
import { waitForElementAnimations } from '@core/pageTransitions.ts';
import { currentTimelineId } from '@features/chat/chatuimanager/conversationScrollRestoration.ts';
import { CHAT_CONVERSATION_CONTENT_HIDDEN_CLASS, CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import type { ChatUIManagerContext } from '@features/chat/chatuimanager/types.ts';

const CHAT_MAIN_CONTAINER_SELECTOR = '.chat-main-container';
const COMPOSER_AREA_SELECTOR = '.chat-input-area';
const CONVERSATION_TRANSITION_CLASS = 'chat-main-container--conversation-transition';
const COMPOSER_FOLD_PROPERTY = '--chat-composer-fold-progress';
export const COMPOSER_TRANSITION_FOLDED_CLASS = 'chat-input-area--transition-folded';
export type ConversationTransitionContentPhase = 'hidden' | 'loading' | 'ready';

const resolveMainContainer = (context: ChatUIManagerContext): HTMLElement | null => {
    const candidate = context.dependencies.optionalUI(CHAT_MAIN_CONTAINER_SELECTOR);
    return candidate instanceof HTMLElement ? candidate : null;
};

export const isConversationTransitionActive = (context: ChatUIManagerContext): boolean => {
    return context.state.activeConversationTransitionId !== null;
};

export const beginConversationTransition = (context: ChatUIManagerContext, transitionId: number): void => {
    context.state.activeConversationTransitionId = transitionId;
    context.state.advancedScrollPreviewVisibilityController?.suspend();
    const mainContainer = resolveMainContainer(context);
    if (!mainContainer) {
        return;
    }
    setConversationInteraction(mainContainer, false);
    context.dependencies.toggleClassName(mainContainer, CONVERSATION_TRANSITION_CLASS, true);
    context.dependencies.updateAttribute(mainContainer, 'aria-busy', 'true');
};

const setConversationInteraction = (mainContainer: HTMLElement, interactive: boolean): void => {
    const composer = dom.resolve(COMPOSER_AREA_SELECTOR, mainContainer);
    if (composer instanceof HTMLElement) {
        composer.inert = !interactive;
        composer.classList.toggle(COMPOSER_TRANSITION_FOLDED_CLASS, !interactive);
    }
    for (const surface of dom.resolveAll('.chat-header-actions, .conversation-title-wrapper, .chat-messages-area', mainContainer)) {
        if (surface instanceof HTMLElement) surface.inert = !interactive;
    }
    dom.resolve('.chat-previews-container', mainContainer)?.toggleAttribute('data-presence-suspended', !interactive);
};

const setConversationLoadingVisible = (mainContainer: HTMLElement, visible: boolean): void => {
    const loading = dom.resolve(CHAT_SELECTORS.CONVERSATION_LOADING, mainContainer);
    if (loading instanceof HTMLElement) setPresenceHidden(loading, !visible, { visualOnly: true });
};

const waitForSurfaceTransition = async (surface: Element, property: string, signal: AbortSignal): Promise<void> => {
    const animations = surface.getAnimations().filter((animation) => animation instanceof CSSTransition && animation.transitionProperty === property);
    if (animations.length === 0) return;
    try {
        await waitForElementAnimations(surface, { ensureStarted: false, animations, signal });
    } catch (error) {
        if (!isAbortError(error)) errorHandler.warn('ChatConversationTransition', 'Conversation surface animation did not complete', ensureError(error));
    } finally {
        if (!signal.aborted) {
            for (const animation of animations) {
                if (animation.playState === 'running') animation.finish();
            }
        }
    }
};

const awaitScrollRestoreWhileVisible = async (settlement: Promise<void>, document: Document, signal: AbortSignal): Promise<void> => {
    if (document.visibilityState === 'hidden' || signal.aborted) return;
    const hidden = new AbortController();
    const onVisibilityChange = (): void => {
        if (document.visibilityState === 'hidden') hidden.abort();
    };
    document.addEventListener('visibilitychange', onVisibilityChange);
    try {
        await runWithAbortSignalScope([signal, hidden.signal], (visibleSignal) => raceWithAbortSignal(settlement, visibleSignal));
    } catch (error) {
        if (!isAbortError(error)) throw error;
    } finally {
        document.removeEventListener('visibilitychange', onVisibilityChange);
    }
};

export const setConversationTransitionContentPhase = async (context: ChatUIManagerContext, transitionId: number, phase: ConversationTransitionContentPhase, signal: AbortSignal): Promise<void> => {
    if (signal.aborted || context.state.activeConversationTransitionId !== transitionId) return;
    const mainContainer = resolveMainContainer(context);
    if (mainContainer === null) return;
    if (phase === 'loading') {
        setConversationLoadingVisible(mainContainer, true);
        return;
    }
    const content = dom.resolve(CHAT_SELECTORS.MESSAGES_CONTAINER, mainContainer);
    if (!(content instanceof HTMLElement)) return;
    dom.flush();
    const composer = dom.resolve(COMPOSER_AREA_SELECTOR, mainContainer);
    const activeRestore = context.state.activeConversationScrollRestore;
    const restoration = phase === 'ready' && activeRestore?.conversationId === currentTimelineId(context) ? activeRestore : null;
    if (restoration !== null) {
        await awaitScrollRestoreWhileVisible(restoration.firstMovement.promise, content.ownerDocument, signal);
    } else if (phase === 'hidden' && composer !== null) {
        await waitForSurfaceTransition(composer, COMPOSER_FOLD_PROPERTY, signal);
    }
    if (signal.aborted || context.state.activeConversationTransitionId !== transitionId) return;
    content.classList.toggle(CHAT_CONVERSATION_CONTENT_HIDDEN_CLASS, phase === 'hidden');
    if (phase === 'ready') {
        setConversationLoadingVisible(mainContainer, false);
        if (composer instanceof HTMLElement) composer.inert = false;
    }
    if (restoration !== null) restoration.messagesArea.inert = false;
    await waitForSurfaceTransition(content, 'opacity', signal);
    if (restoration !== null) await awaitScrollRestoreWhileVisible(restoration.settled.promise, content.ownerDocument, signal);
};

export const completeConversationTransition = (context: ChatUIManagerContext, transitionId: number): void => {
    if (context.state.activeConversationTransitionId !== transitionId) {
        return;
    }
    context.state.activeConversationTransitionId = null;
    const mainContainer = resolveMainContainer(context);
    if (mainContainer) {
        setConversationInteraction(mainContainer, true);
        setConversationLoadingVisible(mainContainer, false);
        const content = dom.resolve(CHAT_SELECTORS.MESSAGES_CONTAINER, mainContainer);
        content?.classList.remove(CHAT_CONVERSATION_CONTENT_HIDDEN_CLASS);
        context.dependencies.toggleClassName(mainContainer, CONVERSATION_TRANSITION_CLASS, false);
        context.dependencies.updateAttribute(mainContainer, 'aria-busy', null);
    }
    context.state.chatChromeVisibilityRuntime?.reset();
    context.state.advancedScrollPreviewVisibilityController?.resume();
};
