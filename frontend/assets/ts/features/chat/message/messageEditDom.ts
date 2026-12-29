/* SoAI - Chat message edit DOM transforms [frontend/assets/ts/features/chat/message/messageEditDom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { preparePresenceEnter } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { createBusyDisabledToken, getBusyDisabledToken, setBusyDisabledState, type BusyDisabledTarget } from '@core/ui/controls/busyDisabledState.ts';
import type { ChatMessage } from '@features/chat/ChatTypes.ts';
import { createEditAttachmentStrip, renderEditTextareaMarkup } from '@features/chat/message/messageEditAttachmentDom.ts';
import { preserveStableAttachmentThumbnailVisuals } from '@features/chat/attachments/attachmentThumbnailDom.ts';
import { animateMessageEditLayout, captureMessageEditLayout } from '@features/chat/message/messageEditLayout.ts';

const MESSAGE_EDITING_CLASS = 'is-editing';

type RestoreRenderedMessageTextArguments = {
    container: HTMLElement;
    message: ChatMessage;
    renderMessageTextContent: (message: ChatMessage) => string;
    postRender: (container: Element | null) => void;
};

const beginMessageTextEditing = (container: HTMLElement, editableText: string, removeIcon: TrustedHtml): HTMLTextAreaElement | null => {
    const messageTextNode = dom.resolve('.message-text', container);
    if (!(messageTextNode instanceof HTMLElement)) {
        return null;
    }
    const layout = captureMessageEditLayout(container);
    if (layout !== null) dom.setStyle(layout.content, '--chat-message-edit-inline-size', `${layout.size.width}px`);
    const attachmentStrip = createEditAttachmentStrip(messageTextNode, removeIcon);
    dom.setHTML(messageTextNode, renderEditTextareaMarkup(), { escape: false });
    if (attachmentStrip !== null) {
        messageTextNode.append(attachmentStrip);
    }
    const textarea = dom.resolve('textarea', messageTextNode);
    if (!(textarea instanceof HTMLTextAreaElement)) {
        return null;
    }
    textarea.value = editableText;
    textarea.defaultValue = editableText;
    textarea.focus();
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    container.classList.add(MESSAGE_EDITING_CLASS);
    animateMessageEditLayout(layout);
    preparePresenceEnter(messageTextNode, true)();
    return textarea;
};

const isMessageTextEditing = (container: HTMLElement | null): boolean => container !== null && container.classList.contains(MESSAGE_EDITING_CLASS);

const resolveMessageTextEditingBusyTargets = (container: HTMLElement): BusyDisabledTarget[] => {
    return dom.resolveAll('.message-edit-input, .edit-message-cancel-btn, .message-edit-remove-attachment-btn', container).filter((element): element is BusyDisabledTarget => element instanceof HTMLButtonElement || element instanceof HTMLInputElement || element instanceof HTMLSelectElement || element instanceof HTMLTextAreaElement || element instanceof HTMLAnchorElement);
};

const setMessageTextEditingBusy = (container: HTMLElement, busy: boolean): void => {
    for (const target of resolveMessageTextEditingBusyTargets(container)) {
        if (busy) {
            setBusyDisabledState(target, { isBusy: true, createToken: createBusyDisabledToken, reuseExistingToken: true, tooltip: null, spinner: 'none' });
            continue;
        }
        const token = getBusyDisabledToken(target);
        if (token !== null) {
            setBusyDisabledState(target, { isBusy: false, token });
        }
    }
};

const restoreRenderedMessageText = (inputArguments: RestoreRenderedMessageTextArguments): void => {
    const layout = captureMessageEditLayout(inputArguments.container);
    if (layout !== null) dom.setStyle(layout.content, '--chat-message-edit-inline-size', null);
    inputArguments.container.classList.remove(MESSAGE_EDITING_CLASS);
    const messageTextNode = dom.resolve('.message-text', inputArguments.container);
    if (!(messageTextNode instanceof HTMLElement)) {
        return;
    }
    const currentAttachmentStrip = dom.resolve('.message-edit-attachment-strip', messageTextNode);
    const textHtml = inputArguments.renderMessageTextContent(inputArguments.message);
    const trusted = toTrustedUiHtml(textHtml);
    dom.setHTML(messageTextNode, trusted, { escape: false });
    const nextAttachmentStrip = dom.resolve('.message-attachment-strip', messageTextNode);
    if (currentAttachmentStrip instanceof HTMLElement && nextAttachmentStrip instanceof HTMLElement) {
        preserveStableAttachmentThumbnailVisuals(currentAttachmentStrip, nextAttachmentStrip);
    }
    inputArguments.postRender(messageTextNode);
    animateMessageEditLayout(layout);
    preparePresenceEnter(messageTextNode, true)();
};

export { beginMessageTextEditing, isMessageTextEditing, restoreRenderedMessageText, setMessageTextEditingBusy };
