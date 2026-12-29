/* SoAI - Nested thinking scroll ownership during opening motion [frontend/assets/ts/features/chat/message/inlineActivityDetailsOpeningScroll.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isMainTimelineKeyboardScrollEvent } from '@features/chat/mainTimelineScroll.ts';
import { dom } from '@core/dom/dom.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { calculateScrollTopForBand, scrollElementTo } from '@core/scroll.ts';
import { waitForElementAnimations } from '@core/pageTransitions.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { CHAT_SELECTORS } from '@features/chat/chatConstants.ts';

const openingScrollByActivity = new WeakMap<HTMLElement, AbortController>();

const cancelInlineActivityOpeningScroll = (activity: HTMLElement): void => {
    openingScrollByActivity.get(activity)?.abort();
    openingScrollByActivity.delete(activity);
};

const revealInlineActivityInConversation = (activity: HTMLElement): void => {
    cancelInlineActivityOpeningScroll(activity);
    const area = activity.closest(CHAT_SELECTORS.MESSAGES_AREA);
    const scope = area?.closest('.chat-main-container');
    const details = dom.resolve(':scope > .inline-activity-details', activity);
    if (!(area instanceof HTMLElement) || !(scope instanceof HTMLElement) || !(details instanceof HTMLElement)) return;
    const controller = new AbortController();
    openingScrollByActivity.set(activity, controller);
    const cancel = (): void => controller.abort();
    for (const type of ['wheel', 'touchstart', 'pointerdown']) area.addEventListener(type, cancel, { passive: true, signal: controller.signal });
    area.addEventListener(
        'keydown',
        (event) => {
            if (isMainTimelineKeyboardScrollEvent(event)) cancel();
        },
        { signal: controller.signal }
    );
    void waitForElementAnimations(details, { signal: controller.signal })
        .then(() => {
            if (controller.signal.aborted || !activity.isConnected || activity.getAttribute('data-collapsed') !== 'false') return;
            const viewport = measureLayoutBox(area);
            const bounds = measureLayoutBox(activity);
            const header = dom.resolve('.chat-conversation-header', scope);
            const composer = dom.resolve('.chat-input-wrapper', scope);
            const headerBounds = header instanceof HTMLElement ? measureLayoutBox(header) : null;
            const composerBounds = composer instanceof HTMLElement ? measureLayoutBox(composer) : null;
            const topInset = headerBounds && headerBounds.height > 0 ? Math.max(0, headerBounds.bottom - viewport.top) : 0;
            const bottomInset = composerBounds && composerBounds.height > 0 && composerBounds.right > viewport.left && composerBounds.left < viewport.right ? Math.max(0, viewport.bottom - composerBounds.top) : 0;
            const top = calculateScrollTopForBand({ viewportTop: viewport.top, viewportHeight: area.clientHeight, scrollTop: area.scrollTop, scrollHeight: area.scrollHeight }, bounds, { topInset, bottomInset, onlyIfOutside: true, oversizedPlacement: 'start' });
            if (Math.abs(top - area.scrollTop) >= 1) scrollElementTo(area, { top, behavior: 'smooth' });
        })
        .catch((error) => {
            if (!isAbortError(error)) errorHandler.warn('InlineActivityDetails', 'Activity visibility adjustment failed', ensureError(error));
        })
        .finally(() => {
            controller.abort();
            if (openingScrollByActivity.get(activity) === controller) openingScrollByActivity.delete(activity);
        });
};

const followInlineActivityDetailsOpeningBottom = (details: HTMLElement): void => {
    details.scrollTop = details.scrollHeight;
    const animations = details.getAnimations();
    const windowRef = details.ownerDocument.defaultView;
    if (animations.length === 0 || windowRef === null) return;
    const lifetime = new AbortController();
    const observer = new windowRef.ResizeObserver(() => {
        if (!details.isConnected || details.parentElement?.getAttribute('data-collapsed') !== 'false') {
            stop();
            return;
        }
        if (!lifetime.signal.aborted) details.scrollTop = details.scrollHeight;
    });
    observer.observe(details);
    const content = dom.resolve('.message-thinking-phase', details);
    if (content instanceof HTMLElement) observer.observe(content);
    const stop = (): void => {
        observer.disconnect();
        lifetime.abort();
    };
    for (const type of ['wheel', 'touchstart', 'pointerdown']) details.addEventListener(type, stop, { passive: true, signal: lifetime.signal });
    details.addEventListener(
        'keydown',
        (event) => {
            if (isMainTimelineKeyboardScrollEvent(event)) stop();
        },
        { passive: true, signal: lifetime.signal }
    );
    const settle = (): void => {
        if (animations.some((animation) => animation.playState === 'running' || animation.playState === 'paused')) return;
        if (!lifetime.signal.aborted && details.isConnected && details.parentElement?.getAttribute('data-collapsed') === 'false') details.scrollTop = details.scrollHeight;
        stop();
    };
    for (const animation of animations) {
        animation.addEventListener('finish', settle, { once: true, signal: lifetime.signal });
        animation.addEventListener('cancel', settle, { once: true, signal: lifetime.signal });
    }
    settle();
};

export { cancelInlineActivityOpeningScroll, followInlineActivityDetailsOpeningBottom, revealInlineActivityInConversation };
