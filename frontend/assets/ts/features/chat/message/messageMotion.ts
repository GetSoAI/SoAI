/* SoAI - Shared chat message motion helpers [frontend/assets/ts/features/chat/message/messageMotion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { animatePresenceMorph, measurePresenceSize, removeWithPresence, requestPresenceEnter } from '@core/animations/presence/public.ts';
import { resolveMaxCssAnimationTotalMs } from '@core/animations/parseMaxCssDurationMs.ts';
import { dom } from '@core/dom/dom.ts';
import type { TrustedHtml } from '@core/security/public.ts';

const chatMessageEnterAnimationClass = 'fade-slide-in';
const assistantStartupEntranceClass = 'chat-startup-entrance';
const CHAT_MESSAGE_ENTER_PRESERVED_CLASS_NAMES: ReadonlySet<string> = new Set([chatMessageEnterAnimationClass, assistantStartupEntranceClass]);
const deletedMessageContentClass = 'message-content--deleted';
const chatMessageAnimationCleanupBufferMs = 50;

type ChatMessageInsertAnimationOptions = {
    suppressInsertAnimations?: boolean;
    opensSpace?: boolean;
};

const applySelfCleaningAnimationClasses = (element: HTMLElement, ...classNames: readonly string[]): void => {
    element.classList.add(...classNames);
    const view = element.ownerDocument.defaultView;
    let timeoutId: number | null = null;
    let frameId: number | null = null;
    const cleanup = (): void => {
        element.removeEventListener('animationend', onEnd);
        if (timeoutId !== null) {
            view?.clearTimeout(timeoutId);
            timeoutId = null;
        }
        if (frameId !== null) {
            view?.cancelAnimationFrame(frameId);
            frameId = null;
        }
        element.classList.remove(...classNames);
    };
    const onEnd = (event: AnimationEvent): void => {
        if (event.target === element) {
            cleanup();
        }
    };
    element.addEventListener('animationend', onEnd);
    if (view) {
        frameId = view.requestAnimationFrame(() => {
            frameId = null;
            timeoutId = view.setTimeout(cleanup, resolveMaxCssAnimationTotalMs(element) + chatMessageAnimationCleanupBufferMs);
        });
    }
};

const applyChatMessageEnterAnimation = (element: HTMLElement, options: ChatMessageInsertAnimationOptions = {}): void => {
    requestPresenceEnter(element, options.opensSpace === true);
    if (options.suppressInsertAnimations !== true) applySelfCleaningAnimationClasses(element, chatMessageEnterAnimationClass);
};

const applyAssistantStartupEntrance = (elements: readonly HTMLElement[]): void => {
    for (const element of elements) {
        requestPresenceEnter(element, false);
        applySelfCleaningAnimationClasses(element, chatMessageEnterAnimationClass, assistantStartupEntranceClass);
    }
};

const resolveMessageContent = (root: HTMLElement): HTMLElement | null => {
    const content = dom.resolve(':scope > .message-content', root);
    return content instanceof HTMLElement ? content : null;
};

const isDeletedMessage = (root: HTMLElement): boolean => resolveMessageContent(root)?.classList.contains(deletedMessageContentClass) === true;

const withMessageDeletionMotion = <Result>(root: HTMLElement, nextMarkup: TrustedHtml, update: () => Result): Result => {
    const wasDeleted = isDeletedMessage(root);
    const content = wasDeleted === nextMarkup.html.includes(deletedMessageContentClass) ? null : resolveMessageContent(root);
    const previousSize = content === null ? null : measurePresenceSize(content);
    const result = update();
    if (previousSize === null || isDeletedMessage(root) === wasDeleted) return result;
    const nextContent = resolveMessageContent(root);
    const nextSize = nextContent === null ? null : measurePresenceSize(nextContent);
    if (nextContent !== null && nextSize !== null) animatePresenceMorph(nextContent, previousSize, nextSize, { preserveWrapping: true, overrideWidthLimits: true });
    return result;
};

const removeChatMessage = (element: HTMLElement): void => {
    if (!isDeletedMessage(element)) {
        element.remove();
        return;
    }
    element.removeAttribute('data-id');
    element.setAttribute('data-presence-atomic', '');
    removeWithPresence(element);
};

export { applyAssistantStartupEntrance, applyChatMessageEnterAnimation, CHAT_MESSAGE_ENTER_PRESERVED_CLASS_NAMES, removeChatMessage, withMessageDeletionMotion };
export type { ChatMessageInsertAnimationOptions };
