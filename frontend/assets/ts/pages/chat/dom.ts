/* SoAI - Chat page DOM contracts [frontend/assets/ts/pages/chat/dom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isHTMLElement } from '@core/typeGuards.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';

type ChatPageDomHost = PageDomOwnerHost & {
    getDomContext: () => Element | Document | null;
    requireHTMLElement: (selector: string | Element, context?: Element) => HTMLElement;
    optionalHTMLElement: (selector: string | Element, context?: Element) => HTMLElement | null;
};
const MESSAGE_WINDOW_LOADING_LABEL_CLASS = 'chat-message-window-loading-label';

export const requireChatRoot = (host: Pick<ChatPageDomHost, 'getDomContext'>): HTMLElement => {
    const root = host.getDomContext();
    if (!isHTMLElement(root)) {
        throw new Error('ChatPage requires a host container');
    }
    return root;
};

export const requireMessageWindowLoadingLabel = (element: HTMLElement): HTMLElement => {
    const label = Array.from(element.children).find((child): child is HTMLElement => {
        return child instanceof HTMLElement && child.classList.contains(MESSAGE_WINDOW_LOADING_LABEL_CLASS);
    });
    if (label === undefined) {
        throw new Error('Message window loading element is missing its label');
    }
    return label;
};

export type { ChatPageDomHost };
