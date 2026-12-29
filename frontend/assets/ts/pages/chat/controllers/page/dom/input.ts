/* SoAI - Chat page input [frontend/assets/ts/pages/chat/controllers/page/dom/input.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isInstanceOf } from '@core/typeGuards.ts';
import { animatePresenceMorph, stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { normalizeChatMobileAuxiliaryAction } from '@core/chat/parameters/mobileAuxiliaryAction.ts';
import type { Conversation } from '@features/chat/public.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';
import { applyChatInputActionVisibility } from '@pages/chat/controllers/chatUiVisibility.ts';
import type { VisionSupportHost } from '@pages/chat/controllers/page/guards/modelVisionSupportController.ts';
import type { ChatConversationDomHost, ChatIconResolver, ChatPageDomHost, ChatParameters } from '@pages/chat/controllers/page/dom/contracts.ts';
import { syncCameraInputActionSupport } from '@pages/chat/controllers/page/dom/cameraController.ts';
import { syncChatInputActionSupport } from '@pages/chat/controllers/page/dom/inputActionSupportController.ts';
import { renderMobileAuxiliaryAction } from '@pages/chat/controllers/page/dom/mobileAuxiliaryActionController.ts';

interface ChatInputUiStateHost {
    resizeChatInput(textarea: Element): void;
    updateInputState(): void;
    updateEmptyStateInputHint(): void;
}

interface ChatInputMutationHost extends ChatInputUiStateHost {
    setUIValue(target: Element, value: string, options?: { attribute?: string }): void;
}

interface ChatExportButtonHost extends PageDomOwnerHost {
    exportCount?: number;
    currentConversation(): Conversation | null;
    isConversationExecuting(conversationId: string): boolean;
}
type ChatInputActionHost = ChatConversationDomHost;

const requestedExportButtonHidden = new WeakMap<HTMLButtonElement, boolean>();

const applyInputActionVisibility = (host: ChatInputActionHost & VisionSupportHost, parameters: ChatParameters, getIcon: ChatIconResolver): void => {
    const auxiliaryAction = normalizeChatMobileAuxiliaryAction(parameters.inputActionMobileAuxiliaryAction);
    renderMobileAuxiliaryAction(host, parameters, getIcon);
    applyChatInputActionVisibility(
        {
            pageDom: host.pageDom
        },
        {
            voiceEnabled: parameters.inputActionVoiceEnabled === true,
            callEnabled: parameters.inputActionCallEnabled === true,
            fileUploadEnabled: parameters.inputActionFileUploadEnabled === true,
            cameraEnabled: parameters.inputActionCameraEnabled === true,
            promptsEnabled: parameters.inputActionPromptsEnabled === true,
            newConversationEnabled: parameters.inputActionNewConversationEnabled === true,
            characterMapEnabled: parameters.inputActionCharacterMapEnabled === true,
            sketchEnabled: parameters.inputActionSketchEnabled === true,
            findEnabled: parameters.inputActionFindEnabled === true,
            tokenCounterEnabled: parameters.inputActionTokenCounterEnabled === true && auxiliaryAction !== 'token_counter',
            tokenCounterAuxiliaryEnabled: auxiliaryAction === 'token_counter'
        }
    );
    syncCameraInputActionSupport(host);
    syncChatInputActionSupport(host);
};

const refreshChatInputUiState = (host: ChatInputUiStateHost, input: HTMLTextAreaElement): void => {
    host.resizeChatInput(input);
    host.updateInputState();
    host.updateEmptyStateInputHint();
};

const insertTranscription = (host: ChatInputMutationHost, input: HTMLTextAreaElement | null, text: string, noteDraftChanged: (value: string) => void, options: { focus?: boolean } = {}): void => {
    if (!input) {
        return;
    }
    const currentValue = input.value;
    const separator = currentValue.length > 0 && !currentValue.endsWith(' ') ? ' ' : '';
    const newValue = currentValue + separator + text;
    host.setUIValue(input, newValue, { attribute: 'value' });
    if (options.focus !== false) input.focus();
    refreshChatInputUiState(host, input);
    noteDraftChanged(newValue);
};

const resizeChatInput = (host: Pick<ChatPageDomHost, 'dom'>, textarea: Element): void => {
    if (!isInstanceOf(textarea, HTMLTextAreaElement)) {
        throw new TypeError('Chat input requires a textarea element');
    }
    const maxHeight = 120;
    const visibleHeight = textarea.offsetHeight;
    stopPresenceAnimation(textarea);
    host.dom.setStyle(textarea, '--chat-input-height', '');
    if (textarea.value.length === 0) {
        host.dom.setStyle(textarea, 'overflowY', 'hidden');
    } else {
        const scrollHeight = textarea.scrollHeight;
        const borderBlockSize = Math.max(textarea.offsetHeight - textarea.clientHeight, 0);
        const requiredHeight = scrollHeight + borderBlockSize;
        const needsExpansion = scrollHeight > textarea.clientHeight;
        if (needsExpansion) {
            host.dom.setStyle(textarea, '--chat-input-height', `${Math.min(requiredHeight, maxHeight)}px`);
        }
        host.dom.setStyle(textarea, 'overflowY', requiredHeight > maxHeight ? 'auto' : 'hidden');
    }
    const width = textarea.offsetWidth;
    animatePresenceMorph(textarea, { width, height: visibleHeight }, { width, height: textarea.offsetHeight }, { preserveWrapping: true, fadeChildren: false });
};

const updateExportButtonVisibility = (host: ChatExportButtonHost): void => {
    const conversation = host.exportCount === undefined ? host.currentConversation() : null;
    const messageCount = host.exportCount ?? conversation?.history?.totalCount ?? conversation?.messageCount ?? conversation?.messages.length ?? 0;
    const hasMessages = messageCount > 0;
    const isRunning = conversation?.id ? host.isConversationExecuting(conversation.id) : false;
    for (const candidate of host.pageDom.query('.export-btn')) {
        if (!(candidate instanceof HTMLButtonElement)) {
            continue;
        }
        const hidden = !hasMessages;
        if (requestedExportButtonHidden.get(candidate) !== hidden) {
            requestedExportButtonHidden.set(candidate, hidden);
            host.pageDom.toggleClass(candidate, 'u-hidden', hidden);
        }
        candidate.toggleAttribute('disabled', !hasMessages || isRunning);
    }
};

export { applyInputActionVisibility, insertTranscription, refreshChatInputUiState, resizeChatInput, updateExportButtonVisibility };
export type { ChatInputUiStateHost };
