/* SoAI - Chat page setup [frontend/assets/ts/pages/chat/controllers/page/events/setup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { bindRichTextFootnoteNavigation } from '@core/richtextrenderer/footnoteNavigation.ts';
import { bindDataActionListener } from '@core/dom/dataActionBinding.ts';
import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { dom } from '@core/dom/dom.ts';
import { bindMenuDismissal } from '@core/menuDismissal.ts';
import { bindBoundedVerticalResize } from '@core/dom/boundedVerticalResize.ts';
import { isChatActionId } from '@features/chat/public.ts';
import type { ChatRootEventsHost } from '@pages/chat/controllers/page/events/contracts.ts';
import { handleRootActionClick, handleRootBlur, handleRootChange, handleRootInput, handleRootMessageCountdownHold, handleRootPointerDown, handleRootPointerOut, handleRootPointerOver } from '@pages/chat/controllers/page/events/handlers.ts';
import { handleRootKeydown } from '@pages/chat/controllers/page/events/keyboardController.ts';
import { bindChatHoldShortcuts } from '@pages/chat/controllers/page/events/ChatHoldShortcutDomain.ts';
import { CHAT_MODEL_OPEN_MENU_SELECTOR, CHAT_MODEL_OPEN_TRIGGER_SELECTOR } from '@pages/chat/controllers/chatmodelcontrol/chatModelControlDomController.ts';

const bindChatActionClicks = (host: ChatRootEventsHost, root: HTMLElement, signal: AbortSignal, isAvailable?: () => boolean): void => {
    bindDataActionListener({
        root,
        eventType: 'click',
        beforeEvent: () => isAvailable?.() === false,
        signal,
        isAction: isChatActionId,
        preventDefault: 'never',
        onAction: ({ event, action, actionElement }): void => handleRootActionClick(host, event, action, actionElement)
    });
    bindRichTextFootnoteNavigation(root, signal, '.chat-message', (target) => host.messages.revealElementFromUserAction(target));
};

const setupChatRootEvents = (host: ChatRootEventsHost, signal: AbortSignal, options: { includeClick?: boolean } = {}): void => {
    const root = host.shell.ensureRootElement();
    const includeClick = options.includeClick !== false;
    bindChatHoldShortcuts(host, root, signal);
    bindBoundedVerticalResize(root, '.inline-activity[data-collapsed="false"] > .inline-activity-details', signal);
    const handlePointerOver = (event: Event): void => handleRootPointerOver(host, event);
    const handlePointerOut = (event: Event): void => handleRootPointerOut(host, event);
    const handlePointerDown = (event: Event): void => handleRootPointerDown(host, event);
    const handleInput = (event: Event): void => handleRootInput(host, event);
    const handleChange = (event: Event): void => handleRootChange(host, event);
    const handleKeydown = (event: Event): void => handleRootKeydown(host, event);
    const handleBlur = (event: Event): void => handleRootBlur(host, event);
    bindMenuDismissal({ documentRef: root.ownerDocument, elements: () => dom.resolveAll(`${CHAT_MODEL_OPEN_MENU_SELECTOR}, ${CHAT_MODEL_OPEN_TRIGGER_SELECTOR}`, root), isOpen: () => dom.resolve(CHAT_MODEL_OPEN_MENU_SELECTOR, root) !== null, dismiss: () => host.shell.closeChatModelControlMenu(), signal });
    const dismissExternalModelFocus = (event: Event): void => {
        if (event.target instanceof Node && !root.contains(event.target)) host.shell.closeChatModelControlMenu();
    };
    const handleDocumentKeydown = (event: Event): void => host.shell.sidebarPeek.handleKeydown(event);
    bindEventGroup(
        [
            { target: root.ownerDocument, type: 'focusin', listener: dismissExternalModelFocus },
            { target: root, type: 'pointerover', listener: handlePointerOver },
            { target: root, type: 'pointerout', listener: handlePointerOut },
            { target: root, type: 'pointerdown', listener: handlePointerDown },
            { target: root, type: 'focusin', listener: (event) => handleRootMessageCountdownHold(host, event, true) },
            { target: root, type: 'focusout', listener: (event) => handleRootMessageCountdownHold(host, event, false) },
            { target: root, type: 'input', listener: handleInput },
            { target: root, type: 'change', listener: handleChange },
            { target: root, type: 'keydown', listener: handleKeydown },
            { target: root, type: 'blur', listener: handleBlur, options: { capture: true } },
            { target: root.ownerDocument, type: 'keydown', listener: handleDocumentKeydown }
        ],
        signal
    );
    if (includeClick) {
        bindChatActionClicks(host, root, signal);
    }
};

export { bindChatActionClicks, setupChatRootEvents };
