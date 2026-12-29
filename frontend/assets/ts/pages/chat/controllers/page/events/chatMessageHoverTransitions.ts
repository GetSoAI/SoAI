/* SoAI - Chat page message countdown hold transitions [frontend/assets/ts/pages/chat/controllers/page/events/chatMessageHoverTransitions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isElementNode } from '@core/typeGuards.ts';

type ChatMessageCountdownHoldTransition = {
    messageRoot: Element;
    hold: 'pointer' | 'focus';
};

const resolveChatMessageCountdownHoldTransition = (event: Event): ChatMessageCountdownHoldTransition | null => {
    if (!(event instanceof MouseEvent) && !(event instanceof FocusEvent)) {
        return null;
    }
    if (event instanceof PointerEvent && event.pointerType === 'touch') return null;
    const target = event.target;
    if (!isElementNode(target)) {
        return null;
    }
    const messageRoot = target.closest('.chat-message');
    if (!(messageRoot instanceof Element)) {
        return null;
    }
    const relatedTarget = event.relatedTarget;
    if (isElementNode(relatedTarget) && messageRoot.contains(relatedTarget)) {
        return null;
    }
    return { messageRoot, hold: event instanceof FocusEvent ? 'focus' : 'pointer' };
};

export { resolveChatMessageCountdownHoldTransition };
export type { ChatMessageCountdownHoldTransition };
