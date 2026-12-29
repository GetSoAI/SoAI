/* SoAI - Message window scroll anchor capture and restoration [frontend/assets/ts/features/chat/chatuimanager/messageWindowScrollAnchor.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureLayoutBox, measureViewportBox, type GeometryBox } from '@core/layout/elementGeometry.ts';
import { interfaceScaleFactorFromScope } from '@core/layout/interfaceScale.ts';
import { dom } from '@core/dom/dom.ts';
import { optionalNonNegativeIntegerAttribute } from '@core/dom/attributes.ts';
import { CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import { isConversationEntryElement, resolveConversationEntryElements } from '@features/chat/message/conversationEntryElements.ts';
import { writeMainTimelineScrollTop } from '@features/chat/mainTimelineScroll.ts';

interface MessageWindowScrollAnchor {
    assistantTurnTimestamp: number | null;
    messageId: string;
    offsetTopWithinMessage: number;
}

interface MeasuredAnchorEntry {
    element: HTMLElement;
    messageId: string;
    bounds: GeometryBox;
}

const resolveConversationEntryContainer = (messagesArea: HTMLElement): HTMLElement => {
    const messagesContainer = dom.resolve(CHAT_SELECTORS.MESSAGES_CONTAINER, messagesArea);
    return messagesContainer instanceof HTMLElement ? messagesContainer : messagesArea;
};

const resolveMessageAnchorElement = (messagesArea: HTMLElement, anchor: MessageWindowScrollAnchor): HTMLElement | null => {
    const entries = resolveConversationEntryElements(resolveConversationEntryContainer(messagesArea));
    for (const element of entries) {
        if (element.getAttribute('data-id') === anchor.messageId) return element;
    }
    if (anchor.assistantTurnTimestamp === null) return null;
    for (const element of entries) {
        if (optionalNonNegativeIntegerAttribute(element, 'data-assistant-turn-ts', 'Message window scroll anchor') === anchor.assistantTurnTimestamp) return element;
    }
    return null;
};

const measureAnchorEntry = (element: Element, skipUnlaidOut: boolean): MeasuredAnchorEntry | null => {
    if (!isConversationEntryElement(element)) return null;
    const messageId = element.getAttribute('data-id');
    if (messageId === null || !messageId.trim()) return null;
    const bounds = measureViewportBox(element);
    if (skipUnlaidOut && bounds.top === 0 && bounds.bottom === 0) return null;
    return { element, messageId, bounds };
};

const captureFirstVisibleMessageAnchor = (messagesArea: HTMLElement): MessageWindowScrollAnchor | null => {
    const areaTop = measureViewportBox(messagesArea).top;
    const container = resolveConversationEntryContainer(messagesArea);
    const rows = container.children;
    const orderedBounds = container.parentElement === messagesArea && container.matches(CHAT_SELECTORS.MESSAGES) && areaTop > 0;
    let start = 0;
    let end = rows.length;
    let firstVisible: MeasuredAnchorEntry | null = null;
    while (start < end) {
        const midpoint = orderedBounds && start > 0 ? Math.floor((start + end) / 2) : start;
        let candidateIndex = midpoint;
        let candidate: MeasuredAnchorEntry | null = null;
        for (; candidateIndex < end; candidateIndex += 1) {
            const element = rows.item(candidateIndex);
            if (element === null) break;
            candidate = measureAnchorEntry(element, orderedBounds);
            if (candidate !== null) break;
        }
        if (candidate !== null && candidate.bounds.bottom < areaTop) {
            start = candidateIndex + 1;
        } else {
            if (candidate !== null) firstVisible = candidate;
            end = midpoint;
        }
    }
    if (firstVisible === null) return null;
    const scale = interfaceScaleFactorFromScope(messagesArea);
    return {
        assistantTurnTimestamp: optionalNonNegativeIntegerAttribute(firstVisible.element, 'data-assistant-turn-ts', 'Message window scroll anchor'),
        messageId: firstVisible.messageId,
        offsetTopWithinMessage: areaTop / scale - firstVisible.bounds.top / scale
    };
};

const resolveMessageScrollAnchorScrollTop = (messagesArea: HTMLElement, anchor: MessageWindowScrollAnchor | null): number | null => {
    if (anchor === null) return null;
    const target = resolveMessageAnchorElement(messagesArea, anchor);
    if (target === null) return null;
    const areaRect = measureLayoutBox(messagesArea);
    const targetRect = measureLayoutBox(target);
    const targetScrollTop = messagesArea.scrollTop + targetRect.top - areaRect.top + anchor.offsetTopWithinMessage;
    return targetScrollTop;
};

const restoreMessageScrollAnchor = (messagesArea: HTMLElement, anchor: MessageWindowScrollAnchor | null): boolean => {
    const targetScrollTop = resolveMessageScrollAnchorScrollTop(messagesArea, anchor);
    if (targetScrollTop === null) return false;
    writeMainTimelineScrollTop(messagesArea, targetScrollTop);
    return true;
};

export { captureFirstVisibleMessageAnchor, resolveMessageScrollAnchorScrollTop, restoreMessageScrollAnchor };
export type { MessageWindowScrollAnchor };
