/* SoAI - Chat elicitation preview DOM ownership [frontend/assets/ts/features/chat/elicitation/ChatElicitationPreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { deferUntilPresenceExitsSettle } from '@core/animations/presence/public.ts';
import { CSS_CLASSES } from '@core/cssConstants.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import type { ElicitationType } from '@features/chat/elicitation/ChatElicitationSession.ts';

interface ChatElicitationPreviewDependencies {
    optionalUI(selector: string, context?: Element): Element | null;
    queryUI(selector: string, context?: Element): Element[];
    updateHtml(element: Element, markup: TrustedHtml | string): void;
    toggleClass(element: Element, className: string, add: boolean): void;
    updateAttribute(element: Element, attribute: string, value: string | null): void;
}

const ELICITATION_SELECTORS: Record<ElicitationType, string> = {
    askUser: CHAT_SELECTORS.ASK_USER_PREVIEW,
    secretPrompt: CHAT_SELECTORS.SECRET_PROMPT_PREVIEW,
    toolApproval: CHAT_SELECTORS.TOOL_APPROVAL_PREVIEW
};

const syncUserInputRequired = (dependencies: Pick<ChatElicitationPreviewDependencies, 'optionalUI' | 'queryUI' | 'updateAttribute'>): void => {
    const messages = dependencies.optionalUI(CHAT_SELECTORS.MESSAGES_CONTAINER);
    if (!(messages instanceof HTMLElement)) return;
    const requiresInput = Object.values(ELICITATION_SELECTORS).some((selector) => {
        const element = dependencies.optionalUI(selector);
        return element instanceof HTMLElement && !element.classList.contains(CSS_CLASSES.HIDDEN);
    });
    dependencies.updateAttribute(messages, 'data-user-input-required', requiresInput ? 'true' : null);
    const actions = dependencies.queryUI('.chat-message.assistant .message-content.message-content--with-header > .message-actions', messages);
    const lastRequiredAction = requiresInput ? actions.at(-1) : undefined;
    for (const action of actions) dependencies.updateAttribute(action, 'data-user-input-required', action === lastRequiredAction ? 'true' : null);
};

class ChatElicitationPreview {
    readonly #dependencies: ChatElicitationPreviewDependencies;

    constructor(dependencies: ChatElicitationPreviewDependencies) {
        this.#dependencies = dependencies;
    }

    update(type: ElicitationType, markup: TrustedHtml | null): void {
        const target = this.#dependencies.optionalUI(ELICITATION_SELECTORS[type]);
        if (target instanceof HTMLElement) {
            const visible = Boolean(markup?.html.trim());
            if (visible && markup !== null) this.#dependencies.updateHtml(target, markup);
            this.#dependencies.toggleClass(target, CSS_CLASSES.HIDDEN, !visible);
            this.#dependencies.updateAttribute(target, 'aria-hidden', visible ? 'false' : 'true');
            if (!visible && target.hasChildNodes()) this.#clearHiddenPreview(target);
        }
        syncUserInputRequired(this.#dependencies);
        const previewsContainer = this.#dependencies.optionalUI('.chat-previews-container');
        if (markup?.html.trim() && previewsContainer instanceof HTMLElement) previewsContainer.scrollTop = 0;
    }

    #clearHiddenPreview(target: HTMLElement): void {
        const clear = (): void => {
            if (target.classList.contains(CSS_CLASSES.HIDDEN)) this.#dependencies.updateHtml(target, '');
        };
        queueMicrotask(() => {
            if (!deferUntilPresenceExitsSettle(target, clear)) clear();
        });
    }
}

export { ChatElicitationPreview, syncUserInputRequired };
export type { ChatElicitationPreviewDependencies };
