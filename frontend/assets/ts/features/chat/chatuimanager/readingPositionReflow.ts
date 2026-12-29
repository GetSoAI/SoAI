/* SoAI - Chat reading position across transcript width changes [frontend/assets/ts/features/chat/chatuimanager/readingPositionReflow.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import { beginMainTimelineProgrammaticScroll, isMainTimelineAutoScrollLocked, isMainTimelineScrollRestoring, measureMainTimelineScroll, resolveMainTimelineBottom, writeMainTimelineScrollTop } from '@features/chat/mainTimelineScroll.ts';

const CONVERSATION_HEADER_SELECTOR = '.chat-conversation-header';
const USER_MESSAGE_PREVIEW_SELECTOR = '.user-message-preview';
const READING_BLOCK_SELECTOR = 'p, li, pre, h1, h2, h3, h4, h5, h6, tr, .inline-activity';
const WIDTH_TRANSITION_PROPERTIES: ReadonlySet<string> = new Set(['max-inline-size', 'max-width']);
const activeHolds = new WeakMap<HTMLElement, () => void>();

const isReadingPositionHeld = (messagesArea: HTMLElement): boolean => activeHolds.has(messagesArea);

const findReadingBlock = (messagesRoot: HTMLElement, readingLine: number): Element | null => {
    for (const message of messagesRoot.children) {
        if (measureLayoutBox(message).bottom <= readingLine) continue;
        for (const block of dom.resolveAll(READING_BLOCK_SELECTOR, message)) {
            const bounds = measureLayoutBox(block);
            const preview = block.closest(USER_MESSAGE_PREVIEW_SELECTOR);
            const visibleBottom = preview === null ? bounds.bottom : Math.min(bounds.bottom, measureLayoutBox(preview).bottom);
            if (bounds.height > 0 && visibleBottom > readingLine) return block;
        }
    }
    return null;
};

const captureReadingOffset = (messagesArea: HTMLElement, messagesRoot: HTMLElement): (() => number) | null => {
    const header = dom.resolve(CONVERSATION_HEADER_SELECTOR, messagesArea);
    const areaTop = measureLayoutBox(messagesArea).top;
    const readingLine = header === null ? areaTop : Math.max(areaTop, measureLayoutBox(header).bottom);
    const block = findReadingBlock(messagesRoot, readingLine);
    if (block === null) return null;
    const bounds = measureLayoutBox(block);
    const progress = clampNumber((readingLine - bounds.top) / bounds.height, 0, 1);
    return () => {
        const current = measureLayoutBox(block);
        return current.top + current.height * progress - measureLayoutBox(messagesRoot).top;
    };
};

const holdReadingPositionDuringReflow = (messagesArea: HTMLElement, changeWidth: () => void): void => {
    activeHolds.get(messagesArea)?.();
    const messagesRoot = dom.resolve(CHAT_SELECTORS.MESSAGES_CONTAINER, messagesArea);
    const measureOffset = messagesRoot instanceof HTMLElement && !isMainTimelineAutoScrollLocked(messagesArea) && !isMainTimelineScrollRestoring(messagesArea) ? captureReadingOffset(messagesArea, messagesRoot) : null;
    if (measureOffset === null || !(messagesRoot instanceof HTMLElement)) {
        changeWidth();
        return;
    }
    let offset = measureOffset();
    let intendedTop = messagesArea.scrollTop;
    let appliedTop = intendedTop;
    const follow = (): void => {
        if (!messagesArea.isConnected || isMainTimelineAutoScrollLocked(messagesArea)) return;
        const measurement = measureMainTimelineScroll(messagesArea);
        const clampedByLayout = measurement.scrollTop < appliedTop && measurement.scrollTop === resolveMainTimelineBottom(measurement);
        if (!clampedByLayout) intendedTop += measurement.scrollTop - appliedTop;
        const nextOffset = measureOffset();
        intendedTop += nextOffset - offset;
        offset = nextOffset;
        appliedTop = writeMainTimelineScrollTop(messagesArea, intendedTop, measurement.scrollTop);
    };
    changeWidth();
    const transitions = messagesRoot.getAnimations().filter((animation) => animation instanceof CSSTransition && WIDTH_TRANSITION_PROPERTIES.has(animation.transitionProperty));
    if (transitions.length === 0) {
        follow();
        return;
    }
    const observer = new ResizeObserver(follow);
    const endProgrammaticScroll = beginMainTimelineProgrammaticScroll(messagesArea);
    const release = (): void => {
        observer.disconnect();
        endProgrammaticScroll();
        activeHolds.delete(messagesArea);
    };
    activeHolds.set(messagesArea, release);
    observer.observe(messagesRoot);
    void Promise.allSettled(transitions.map((transition) => transition.finished))
        .then(() => {
            if (activeHolds.get(messagesArea) === release) follow();
        })
        .catch((error) => {
            errorHandler.warn('ChatReadingPosition', 'Reading position did not settle after the width change', ensureError(error));
        })
        .finally(() => {
            if (activeHolds.get(messagesArea) === release) release();
        });
};

export { holdReadingPositionDuringReflow, isReadingPositionHeld };
