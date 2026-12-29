/* SoAI - Chat feature file preview item document markup [frontend/assets/ts/features/chat/chatuimanager/filePreviewItemDocumentMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { i18n } from '@core/i18n/index.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { uiAttr, uiHtml } from '@core/security/uiHtml.ts';

type ChatFilePreviewItemDocumentMarkupArguments = {
    leadingVisualMarkup?: TrustedHtml;
    interactiveBodyAttributesMarkup?: TrustedHtml | undefined;
    interactiveBodyLabel?: string;
    nameHtml: TrustedHtml;
    statusHtml: TrustedHtml;
    showSpinner: boolean;
    actionButtonMarkup: TrustedHtml;
    soaiPathLink?: boolean;
    className?: string;
};

const buildChatFilePreviewItemDocumentMarkup = (inputArguments: ChatFilePreviewItemDocumentMarkupArguments): TrustedHtml => {
    const { leadingVisualMarkup = uiHtml``, interactiveBodyAttributesMarkup, interactiveBodyLabel, nameHtml, statusHtml, showSpinner, actionButtonMarkup, soaiPathLink, className } = inputArguments;
    const spinner = showSpinner ? uiHtml`<span class="loading-spinner file-status-spinner" aria-hidden="true"></span>` : uiHtml``;
    const content = uiHtml`${leadingVisualMarkup}<span class="file-info"><span dir="auto" class="file-name">${nameHtml}</span><span class="file-status">${spinner}<span class="u-truncate">${statusHtml}</span></span></span>`;
    const classes = uiAttr([soaiPathLink === true ? 'soai-path-link' : '', className ?? ''].join(' ').trim());
    if (interactiveBodyAttributesMarkup !== undefined) {
        if (interactiveBodyLabel === undefined || !interactiveBodyLabel.trim()) throw new Error('Interactive attachment preview rows require a label');
        return uiHtml`<div class="file-preview-item document chat-attachment-summary-card--removable ${classes} glass-surface-light glass-surface--bordered glass-surface--rounded"><button type="button" class="chat-attachment-summary-card-body"${interactiveBodyAttributesMarkup} aria-label="${uiAttr(interactiveBodyLabel)}" data-tooltip="${uiAttr(interactiveBodyLabel)}">${content}</button>${actionButtonMarkup}</div>`;
    }
    return uiHtml`<div class="file-preview-item document ${classes} glass-surface-light glass-surface--bordered glass-surface--rounded">${content}${actionButtonMarkup}</div>`;
};

export type { ChatFilePreviewItemDocumentMarkupArguments };
export const renderDraftFileRemoval = (fileId: string, icon: TrustedHtml): TrustedHtml => {
    const label = i18n.t('chat.attachments.removeTooltip');
    return uiHtml`<button type="button" class="ui-round-button ui-round-button--delete remove-file-btn" data-action="${uiAttr(CHAT_ACTIONS.REMOVE_ATTACHED_FILE)}" data-file-id="${uiAttr(fileId)}" aria-label="${uiAttr(label)}" data-tooltip="${uiAttr(label)}">${icon}</button>`;
};

export { buildChatFilePreviewItemDocumentMarkup };
