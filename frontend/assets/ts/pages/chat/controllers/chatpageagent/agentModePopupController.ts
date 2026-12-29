/* SoAI - Agent mode popup lifecycle for the chat input [frontend/assets/ts/pages/chat/controllers/chatpageagent/agentModePopupController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { AgentMode } from '@core/chat/agentMode.ts';
import { replaceContentWithFade } from '@core/animations/contentReplacement.ts';
import { stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { syncTextContent } from '@core/dom/patching.ts';
import { i18n } from '@core/i18n/index.ts';
import { resolveAgentModeLabel } from '@features/chat/public.ts';

interface ActivePopupState {
    element: HTMLElement;
    labelElement: HTMLElement;
    chatInput: HTMLTextAreaElement;
    wrapper: HTMLElement;
    mode: AgentMode;
    focusHandler: () => void;
}

interface AgentModePopupState {
    activePopup: ActivePopupState | null;
}

const createAgentModePopupState = (): AgentModePopupState => ({
    activePopup: null
});

const destroyPopupElement = (state: ActivePopupState): void => {
    state.wrapper.removeEventListener('focusin', state.focusHandler);
    replaceContentWithFade(state.labelElement, state.labelElement.textContent ?? '', (value) => syncTextContent(state.labelElement, value), state.labelElement.textContent, false);
    stopPresenceAnimation(state.element);
    state.element.remove();
};

const removeAgentModePopup = (state: AgentModePopupState): void => {
    if (state.activePopup === null) {
        return;
    }
    destroyPopupElement(state.activePopup);
    state.activePopup = null;
};

const createPopupState = (state: AgentModePopupState, chatInput: HTMLTextAreaElement): ActivePopupState => {
    const wrapper = chatInput.parentElement;
    if (!wrapper) {
        throw new Error('Agent mode popup requires a chat input wrapper');
    }

    const popup = chatInput.ownerDocument.createElement('div');
    popup.className = 'agent-mode-popup';
    popup.setAttribute('data-presence-morph', 'true');
    const labelElement = chatInput.ownerDocument.createElement('span');
    labelElement.className = 'agent-mode-popup-label';
    popup.appendChild(labelElement);
    wrapper.appendChild(popup);

    const focusHandler = (): void => {
        const current = state.activePopup;
        if (current?.element === popup) syncPopupMode(current, current.mode);
    };
    wrapper.addEventListener('focusin', focusHandler);
    return { element: popup, labelElement, chatInput, wrapper, mode: 'chat', focusHandler };
};

const syncPopupMode = (state: ActivePopupState, mode: AgentMode): void => {
    state.mode = mode;
    const message = state.wrapper.closest('.chat-main-container[data-people]') !== null;
    const nextClassName = `agent-mode-popup agent-mode-popup--${message ? 'message' : mode}`;
    if (state.element.className !== nextClassName) {
        state.element.className = nextClassName;
    }
    const nextLabel = message ? i18n.t('chat.message.label') : resolveAgentModeLabel(mode);
    replaceContentWithFade(state.labelElement, nextLabel, (value) => syncTextContent(state.labelElement, value), state.labelElement.textContent, state.labelElement.textContent !== '' && state.chatInput.ownerDocument.activeElement === state.chatInput);
};

const showAgentModePopup = (state: AgentModePopupState, chatInput: HTMLTextAreaElement, mode: AgentMode): void => {
    let current = state.activePopup;
    if (current !== null && (current.chatInput !== chatInput || !current.element.isConnected)) {
        destroyPopupElement(current);
        current = null;
        state.activePopup = null;
    }

    if (current === null) {
        const created = createPopupState(state, chatInput);
        current = created;
        state.activePopup = created;
    }

    syncPopupMode(current, mode);
};

const syncAgentModePopupForInput = (state: AgentModePopupState, chatInput: HTMLTextAreaElement | null, mode: AgentMode): void => {
    if (chatInput === null) {
        removeAgentModePopup(state);
        return;
    }
    showAgentModePopup(state, chatInput, mode);
};

export { createAgentModePopupState, removeAgentModePopup, showAgentModePopup, syncAgentModePopupForInput };
export type { AgentModePopupState };
