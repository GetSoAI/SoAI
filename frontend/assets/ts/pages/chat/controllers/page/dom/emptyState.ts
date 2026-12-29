/* SoAI - Chat page control layer DOM empty state [frontend/assets/ts/pages/chat/controllers/page/dom/emptyState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readTrimmedInputValue } from '@core/dom/formValues.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';
import { isArray } from '@core/typeGuards.ts';
import { CHAT_SELECTORS, type ChatAttachmentManager } from '@features/chat/public.ts';

export const clearStaleCurrentConversationStatusNodes = (container: Element): boolean => {
    let removed = false;
    for (const child of Array.from(container.children)) {
        if (!(child instanceof HTMLElement)) {
            continue;
        }
        if (!child.classList.contains('chat-page-empty-state')) {
            continue;
        }
        child.remove();
        removed = true;
    }
    return removed;
};

export const updateChatEmptyStateInputHint = (host: PageDomOwnerHost, { hasTextInput, hasAttachments }: { hasTextInput: boolean; hasAttachments: boolean }): void => {
    const emptyState = host.pageDom.optionalHTMLElement(`${CHAT_SELECTORS.MESSAGES_CONTAINER} > .chat-page-empty-state`);
    if (!emptyState) return;
    emptyState.classList.toggle('has-input', hasTextInput || hasAttachments);
};

export const updateEmptyStateInputHint = (host: PageDomOwnerHost, chatInput: HTMLTextAreaElement | null, attachmentManager: ChatAttachmentManager | null): void => {
    const hasTextInput = Boolean(chatInput && readTrimmedInputValue(chatInput).length > 0);
    const attachments = attachmentManager && attachmentManager.getAttachments ? attachmentManager.getAttachments() : [];
    updateChatEmptyStateInputHint(host, { hasTextInput, hasAttachments: isArray(attachments) && attachments.length > 0 });
};
