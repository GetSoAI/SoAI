/* SoAI - Chat page input action buttons widget [frontend/assets/ts/pages/chat/controllers/page/markup/ChatInputActionButtonsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderLabelAttributes, securityApi } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { CHAT_ACTIONS, CHAT_CHARACTER_MAP_BUTTON_CLASS, CHAT_SKETCH_BUTTON_CLASS, type ChatPageMarkupContext } from '@features/chat/public.ts';

type ChatInputActionDescriptor = Readonly<{
    actionId: string;
    buttonClassName: string;
    label: string;
    menuOrder: number;
    menuGroup?: 'compose' | 'voice';
    stopLabel?: string;
}>;

const resolveChatInputActionDescriptors = (context: ChatPageMarkupContext): readonly ChatInputActionDescriptor[] => {
    const strings = context.strings;
    return [
        { actionId: CHAT_ACTIONS.NEW_CONVERSATION, menuOrder: 10, buttonClassName: 'new-conversation-input-btn', label: strings.newConversation },
        { actionId: CHAT_ACTIONS.OPEN_CHARACTER_MAP, menuOrder: 110, menuGroup: 'compose', buttonClassName: CHAT_CHARACTER_MAP_BUTTON_CLASS, label: strings.openCharacterMap },
        { actionId: CHAT_ACTIONS.GOTO_PROMPTS, menuOrder: 80, menuGroup: 'compose', buttonClassName: 'goto-prompts-btn', label: strings.gotoPrompts },
        { actionId: CHAT_ACTIONS.TOGGLE_CALL, menuOrder: 130, menuGroup: 'voice', buttonClassName: 'call-btn', label: strings.voiceCallStart },
        { actionId: CHAT_ACTIONS.TOGGLE_RECORDING, menuOrder: 140, menuGroup: 'voice', buttonClassName: 'microphone-btn', label: strings.startRecording, stopLabel: strings.stopRecording },
        { actionId: CHAT_ACTIONS.OPEN_CAMERA, menuOrder: 120, menuGroup: 'compose', buttonClassName: 'camera-btn', label: strings.openCamera },
        { actionId: CHAT_ACTIONS.FIND_OPEN, menuOrder: 15, buttonClassName: 'conversation-find-open u-hidden', label: i18n.t('chat.find.open') },
        { actionId: CHAT_ACTIONS.OPEN_SKETCH, menuOrder: 100, menuGroup: 'compose', buttonClassName: CHAT_SKETCH_BUTTON_CLASS, label: strings.openSketch },
        { actionId: CHAT_ACTIONS.OPEN_ATTACH_MODAL, menuOrder: 90, menuGroup: 'compose', buttonClassName: 'attach-add-btn', label: strings.attachAdd }
    ];
};

const renderMicrophoneIconSlots = (): string => {
    return '<span class="ui-icon chat-action-icon chat-action-icon--microphone microphone-btn-icon--microphone" aria-hidden="true"></span><span class="ui-icon chat-action-icon chat-action-icon--stop microphone-btn-icon--stop" aria-hidden="true"></span><span class="ui-icon chat-action-icon chat-action-icon--close microphone-btn-icon--close" aria-hidden="true"></span>';
};

const renderActionIconSlots = (action: ChatInputActionDescriptor): string => {
    return action.stopLabel ? renderMicrophoneIconSlots() : '<span class="ui-icon chat-action-icon" aria-hidden="true"></span>';
};

const renderMicrophoneLabelDataAttributes = (action: ChatInputActionDescriptor): string => {
    if (!action.stopLabel) {
        return '';
    }
    return ` data-start-label="${securityApi.escapeAttribute(action.label)}" data-stop-label="${securityApi.escapeAttribute(action.stopLabel)}" aria-description="${securityApi.escapeAttribute(i18n.t('chat.holdShortcuts.pushToTalkHint'))}"`;
};

const renderMenuKeepOpenAttribute = (action: ChatInputActionDescriptor): string => {
    return action.actionId === CHAT_ACTIONS.TOGGLE_RECORDING ? ' data-page-actions-menu-keep-open="true"' : '';
};

const renderChatInputActionInlineButtonHtml = (action: ChatInputActionDescriptor): string => {
    return `<button type="button" class="${action.buttonClassName} ui-icon-button chat-input-action-inline" data-action="${action.actionId}"${renderMicrophoneLabelDataAttributes(action)} ${renderLabelAttributes(action.label)}>${renderActionIconSlots(action)}</button>`;
};

const renderChatInputActionMenuButtonHtml = (action: ChatInputActionDescriptor): string => {
    const group = action.menuGroup ? ` data-command-menu-group="${action.menuGroup}"` : '';
    return `<button type="button" data-page-actions-menu-order="${action.menuOrder}"${group} class="${action.buttonClassName} ui-button page-actions__item page-actions__item--compact chat-input-action chat-header-action chat-composer-overflow-action" data-action="${action.actionId}"${renderMicrophoneLabelDataAttributes(action)}${renderMenuKeepOpenAttribute(action)} ${renderLabelAttributes(action.label)}>${renderActionIconSlots(action)}<span class="chat-input-action-label chat-action-label" data-button-text>${securityApi.escapeHtml(action.label)}</span></button>`;
};

const renderChatInputActionButtonsInline = (context: ChatPageMarkupContext): { leading: string; auxiliary: string } => {
    const strings = context.strings;
    const tokenCounterButton = `<button type="button" class="chat-token-counter-btn chat-token-counter-inline ui-icon-button u-hidden" data-action="chat:cycle-token-counter" data-presence-morph ${renderLabelAttributes(strings.tokenCounterTooltip)} aria-description="${securityApi.escapeAttribute(i18n.t('chat.holdShortcuts.parametersHint'))}" aria-pressed="false"><span dir="ltr" class="chat-token-counter-label">${strings.tokenCounterInactive}</span></button>`;
    let leading = '';
    const auxiliary: string[] = [];
    for (const action of resolveChatInputActionDescriptors(context)) {
        const button = renderChatInputActionInlineButtonHtml(action);
        if (action.actionId === CHAT_ACTIONS.NEW_CONVERSATION) {
            leading = button;
        } else {
            auxiliary.push(button);
        }
    }
    auxiliary.push(tokenCounterButton);
    return { leading, auxiliary: auxiliary.join('') };
};

const renderChatHeaderOverflowComposerButtons = (context: ChatPageMarkupContext): string => {
    const strings = context.strings;
    const buttons = resolveChatInputActionDescriptors(context)
        .map((action) => renderChatInputActionMenuButtonHtml(action))
        .join('');
    const tokenCounterButton = `<button type="button" data-page-actions-menu-order="40" data-command-menu-group="chat" class="chat-token-counter-btn chat-token-counter-menu ui-button page-actions__item page-actions__item--compact chat-input-action chat-header-action chat-composer-overflow-action" data-action="chat:cycle-token-counter" data-page-actions-menu-keep-open="true" ${renderLabelAttributes(strings.tokenCounterTooltip)} aria-description="${securityApi.escapeAttribute(i18n.t('chat.holdShortcuts.parametersHint'))}" aria-pressed="false"><span class="ui-icon chat-action-icon" aria-hidden="true"></span><span dir="ltr" class="chat-token-counter-label chat-action-label" data-button-text>${strings.tokenCounterInactive}</span></button>`;
    return `${tokenCounterButton}${buttons}`;
};

export { renderChatInputActionButtonsInline, renderChatHeaderOverflowComposerButtons };
