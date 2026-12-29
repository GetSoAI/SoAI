/* SoAI - Chat feature assistant viewport stability [frontend/assets/ts/features/chat/message/assistantViewportStability.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import { captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { requestAnimatedAutoScrollFollow } from '@features/chat/chatuimanager/autoScrollLockRuntime.ts';
import { captureFirstVisibleMessageAnchor, restoreMessageScrollAnchor, type MessageWindowScrollAnchor } from '@features/chat/chatuimanager/messageWindowScrollAnchor.ts';
import { resolveMainTimelineBottom, isMainTimelineAtBottom, isMainTimelineAutoScrollLocked, isMainTimelineScrollRestoring, writeMainTimelineScrollTop } from '@features/chat/mainTimelineScroll.ts';

type AssistantViewportStability = {
    element: HTMLElement;
    messageAnchor: MessageWindowScrollAnchor | null;
    scrollTop: number;
    stickToBottom: boolean;
};

type AssistantViewportStabilityScope = 'transaction' | 'caller';

const resolveMessagesArea = (container: Element): HTMLElement | null => {
    let current: Element | null = container;
    while (current) {
        if (current instanceof HTMLElement && current.matches(CHAT_SELECTORS.MESSAGES_AREA)) {
            return current;
        }
        current = current.parentElement;
    }
    return null;
};

const captureAssistantViewportStability = (container: Element): AssistantViewportStability | null => {
    const element = resolveMessagesArea(container);
    if (!element) {
        return null;
    }
    const stickToBottom = isMainTimelineAutoScrollLocked(element) && (requestAnimatedAutoScrollFollow(element) || isMainTimelineAtBottom(element));
    return {
        element,
        messageAnchor: stickToBottom ? null : captureFirstVisibleMessageAnchor(element),
        scrollTop: element.scrollTop,
        stickToBottom
    };
};

const applyAssistantViewportStability = (state: AssistantViewportStability): void => {
    if (isMainTimelineScrollRestoring(state.element)) return;
    const stillFollowingBottom = state.stickToBottom && isMainTimelineAutoScrollLocked(state.element);
    if (stillFollowingBottom && requestAnimatedAutoScrollFollow(state.element)) return;
    const maxScrollTop = resolveMainTimelineBottom(state.element);
    if (stillFollowingBottom) {
        writeMainTimelineScrollTop(state.element, maxScrollTop);
        return;
    }
    if (restoreMessageScrollAnchor(state.element, state.messageAnchor)) return;
    const fallbackScrollTop = Math.min(state.scrollTop, maxScrollTop);
    writeMainTimelineScrollTop(state.element, fallbackScrollTop);
};

const restoreAssistantViewportStability = (state: AssistantViewportStability | null): void => {
    if (!state || !state.element.isConnected) {
        return;
    }
    applyAssistantViewportStability(state);
};

const withCapturedAssistantViewportStability = (state: AssistantViewportStability | null, update: () => void): void => {
    const currentState = state !== null && state.element.scrollTop !== state.scrollTop ? captureAssistantViewportStability(state.element) : state;
    restoreAssistantViewportStability(currentState);
    try {
        update();
    } finally {
        restoreAssistantViewportStability(currentState);
    }
};

const withAssistantViewportStability = (container: Element, update: () => void, change: 'content' | 'prepend' = 'content'): void => {
    const state = captureAssistantViewportStability(container);
    const bottomGap = change === 'prepend' && state?.stickToBottom ? resolveMainTimelineBottom(state.element) - state.scrollTop : null;
    const motion = bottomGap === 0 && state?.scrollTop === 0 && container instanceof HTMLElement ? captureReorderMotion(container) : null;
    try {
        update();
    } finally {
        if (bottomGap !== null && state?.element.isConnected && isMainTimelineAutoScrollLocked(state.element)) {
            writeMainTimelineScrollTop(state.element, resolveMainTimelineBottom(state.element) - bottomGap);
            motion?.play(undefined, false);
        } else {
            restoreAssistantViewportStability(state);
        }
    }
};

export { captureAssistantViewportStability, restoreAssistantViewportStability, withAssistantViewportStability, withCapturedAssistantViewportStability };
export type { AssistantViewportStabilityScope };
