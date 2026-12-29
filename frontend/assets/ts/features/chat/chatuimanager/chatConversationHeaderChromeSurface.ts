/* SoAI - Chat conversation header auto-hide chrome surface [frontend/assets/ts/features/chat/chatuimanager/chatConversationHeaderChromeSurface.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parsePositiveCssPixelValue } from '@core/dom/attributes.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { isRtl } from '@core/layout/direction.ts';
import { CSS_CLASSES } from '@core/cssConstants.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import { createChatChromeSurfaceController, type ChatChromeSurfaceController } from '@features/chat/chatuimanager/chatChromeSurfaceController.ts';
import { CHAT_CHROME_AUTO_HIDE_DISTANCE_PX } from '@features/chat/chatuimanager/chatChromeVisibilityPolicy.ts';
import { getElement } from '@features/chat/chatuimanager/dom.ts';
import type { ChatUIManagerContext } from '@features/chat/chatuimanager/types.ts';

const AUTO_HIDDEN_CLASS = 'chat-main-container--conversation-header-auto-hidden';
const CHAT_HEADER_START_BOUNCE_GUARD_PX = CHAT_CHROME_AUTO_HIDE_DISTANCE_PX * 4;
const CONVERSATION_HEADER_SELECTOR = '.chat-conversation-header';
const OPEN_MENU_SELECTOR = '.page-actions__menu--open';

const resolveConversationHeader = (context: ChatUIManagerContext): HTMLElement | null => {
    const header = context.dependencies.optionalUI(CONVERSATION_HEADER_SELECTOR);
    return header instanceof HTMLElement ? header : null;
};

const isTitleEditorOpen = (context: ChatUIManagerContext, header: HTMLElement): boolean => {
    const titleInput = context.dependencies.optionalUI(CHAT_SELECTORS.CONVERSATION_TITLE_INPUT, header);
    return titleInput !== null && !titleInput.classList.contains(CSS_CLASSES.HIDDEN);
};

const hasKeyboardFocus = (header: HTMLElement, documentRef: Document): boolean => {
    const focused = documentRef.activeElement;
    return focused instanceof Element && header.contains(focused) && focused.matches(':focus-visible');
};

const isConversationStartPinned = (context: ChatUIManagerContext, header: HTMLElement): boolean => {
    if (context.dependencies.session.getCurrentConversation()?.history?.hasOlder === true) return false;
    const messagesArea = getElement(context, 'messagesArea');
    if (messagesArea === null) return false;
    const startOffset = measureLayoutBox(header).height + CHAT_CHROME_AUTO_HIDE_DISTANCE_PX;
    if (messagesArea.scrollTop < startOffset) return true;
    const container = header.closest('.chat-main-container');
    if (container !== null && container.classList.contains(AUTO_HIDDEN_CLASS)) return false;
    return messagesArea.scrollTop < startOffset + CHAT_HEADER_START_BOUNCE_GUARD_PX;
};

export const setupChatConversationHeaderChromeSurface = (context: ChatUIManagerContext, isGlobalPinned: () => boolean): ChatChromeSurfaceController => {
    const dependencies = context.dependencies;
    const documentRef = dependencies.dom.getDocument();
    const resolveInteractionElements = (header: HTMLElement): readonly HTMLElement[] => {
        const todo = dependencies.optionalUI('.agent-todo-panel-container');
        return todo instanceof HTMLElement ? [header, todo] : [header];
    };

    const controller = createChatChromeSurfaceController(context, {
        isGlobalPinned,
        config: {
            revealEdge: 'top',
            resolveElement: () => resolveConversationHeader(context),
            resolveInteractionElements,
            resolveRevealBounds: (header) => {
                const container = header.closest('.chat-main-container');
                if (container === null) return null;
                const headerBounds = measureLayoutBox(header);
                const headerOverlap = parsePositiveCssPixelValue(getComputedStyleStrict(header).getPropertyValue('--chat-global-header-overlap'), 0);
                const containerTop = measureLayoutBox(container).top + headerOverlap;
                const sidebarToggle = dependencies.optionalUI(CHAT_SELECTORS.SIDEBAR_TOGGLE, header);
                const sidebarBounds = sidebarToggle === null ? null : measureLayoutBox(sidebarToggle);
                const rtl = isRtl(header);
                const left = sidebarBounds === null || rtl ? headerBounds.left : Math.max(headerBounds.left, sidebarBounds.right);
                const right = sidebarBounds === null || !rtl ? headerBounds.right : Math.min(headerBounds.right, sidebarBounds.left);
                return { ...headerBounds, x: left, left, right, width: Math.max(0, right - left), y: containerTop, top: containerTop, bottom: containerTop + headerBounds.height };
            },
            isPinned: (header) => !dependencies.settings.isAutoHideChatHeaderEnabled() || dependencies.session.isConversationFindOpen?.() === true || isTitleEditorOpen(context, header) || dependencies.optionalUI(OPEN_MENU_SELECTOR, header) !== null || resolveInteractionElements(header).some((surface) => hasKeyboardFocus(surface, documentRef)) || isConversationStartPinned(context, header),
            isRevealBlocked: () => false,
            isTemporaryHideExempt: () => false,
            isPointerTargetIgnored: (target) => target instanceof Element && target.closest(`${CONVERSATION_HEADER_SELECTOR} ${CHAT_SELECTORS.SIDEBAR_TOGGLE}, ${CHAT_SELECTORS.SIDEBAR}, .message-avatar`) !== null,
            project: (header, visible) => {
                const container = header.closest('.chat-main-container');
                if (container === null || container.classList.contains(AUTO_HIDDEN_CLASS) !== visible) return false;
                dependencies.toggleClassName(container, AUTO_HIDDEN_CLASS, !visible);
                return true;
            }
        }
    });

    const header = resolveConversationHeader(context);
    if (header !== null) {
        const sidebarToggle = dependencies.optionalUI(CHAT_SELECTORS.SIDEBAR_TOGGLE, header);
        if (sidebarToggle instanceof HTMLElement) {
            controller.addDisposer(
                dependencies.runtime.on(
                    sidebarToggle,
                    'pointerdown',
                    (event) => {
                        if (event instanceof PointerEvent && event.pointerType === 'mouse' && event.button === 0 && isAvailableFocusTarget(sidebarToggle)) sidebarToggle.focus({ preventScroll: true });
                    },
                    { capture: true, passive: true }
                )
            );
        }
    }
    for (const surface of header === null ? [] : resolveInteractionElements(header)) {
        controller.addDisposer(dependencies.runtime.on(surface, 'focusin', () => controller.commit(), { passive: true }));
    }

    return controller;
};
