/* SoAI - Chat message inline state preservation for DOM replacement [frontend/assets/ts/features/chat/message/chatMessageInlineStatePreservation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { collectAssistantDomState, restoreAssistantDomState, type AssistantDomStatePreservation } from '@features/chat/message/assistantDomState.ts';
import { restoreInlineMediaCardsFromPreservation } from '@features/chat/message/assistantInlineMediaCardPreservation.ts';
import { dom } from '@core/dom/dom.ts';
import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { resolveHTMLElement } from '@core/dom/patching.ts';

type ChatMessageInlineStatePreservation = {
    state: AssistantDomStatePreservation;
};

const resolveChatMessageInlineStateRoot = (entryRoot: Element): HTMLElement | null => {
    if (!(entryRoot instanceof HTMLElement)) {
        return null;
    }
    if (!entryRoot.classList.contains('chat-message')) {
        return entryRoot;
    }
    return resolveHTMLElement(':scope > .message-content > .message-text', entryRoot) ?? entryRoot;
};

const preserveChatMessageInlineState = (entryRoot: Element): ChatMessageInlineStatePreservation | null => {
    const target = resolveChatMessageInlineStateRoot(entryRoot);
    if (target === null) {
        return null;
    }
    return { state: collectAssistantDomState(target) };
};

const restoreChatMessageInlineState = (entryRoot: Element, preserved: ChatMessageInlineStatePreservation | null): void => {
    if (preserved === null) {
        return;
    }
    const target = resolveChatMessageInlineStateRoot(entryRoot);
    if (target === null) {
        return;
    }
    restoreInlineMediaCardsFromPreservation(target, preserved.state.inlineMediaCards);
    restoreAssistantDomState(target, preserved.state);
};

const captureChatDeleteControlFocus = (root: HTMLElement): (() => void) => {
    const active = root.ownerDocument.activeElement;
    if (!(active instanceof HTMLElement) || !root.contains(active) || !active.matches(':focus-visible')) return () => {};
    const action = active.getAttribute('data-action');
    if (action !== CHAT_ACTIONS.DELETE && action !== CHAT_ACTIONS.DELETE_UNDO && action !== CHAT_ACTIONS.DELETE_NOW) return () => {};
    return () => {
        if (active.isConnected || root.ownerDocument.activeElement !== root.ownerDocument.body) return;
        const previous = dom.resolve(`[data-action="${action}"]`, root);
        const nextAction = action === CHAT_ACTIONS.DELETE ? CHAT_ACTIONS.DELETE_UNDO : CHAT_ACTIONS.DELETE;
        const next = previous ?? dom.resolve(`[data-action="${nextAction}"]`, root);
        if (next instanceof HTMLElement) next.focus({ preventScroll: true });
    };
};

export { captureChatDeleteControlFocus, preserveChatMessageInlineState, restoreChatMessageInlineState };
export type { ChatMessageInlineStatePreservation };
