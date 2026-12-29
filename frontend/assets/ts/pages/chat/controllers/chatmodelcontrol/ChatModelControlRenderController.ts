/* SoAI - Chat page model control render controller [frontend/assets/ts/pages/chat/controllers/chatmodelcontrol/ChatModelControlRenderController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readScrollInlineStart, scrollToInlineStart } from '@core/layout/direction.ts';
import { PRESENCE_EXITING_SELECTOR } from '@core/animations/presence/public.ts';
import { parseSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { dom } from '@core/dom/dom.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { waitForElementAnimations } from '@core/pageTransitions.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { SanitizerApi } from '@core/pagecontext/public.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import type { ModelData } from '@core/types/modelTypes.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';
import { normalizeConversationId, type Conversation } from '@features/chat/public.ts';
import { resolveConversationAuthorityLock, type ConversationAuthorityLock } from '@core/chat/conversationAuthorityLock.ts';
import { renderChatModelControlMarkup, type ModelControlMenuOpenState, type ModelControlScope } from '@pages/chat/controllers/chatmodelcontrol/ChatModelControlWidget.ts';
import type { EffectiveModels } from '@pages/chat/controllers/chatmodelcontrol/chatModelControlStateManager.ts';
import { CHAT_MODEL_CONTROL_SELECTOR, CHAT_MODEL_OPEN_MENU_SELECTOR, CHAT_MODEL_SLOTS_SELECTOR, requireChatModelControlScopeFromRoot } from '@pages/chat/controllers/chatmodelcontrol/chatModelControlDomController.ts';
import { reconcileChatModelControl, reconcileChatModelMenu } from '@pages/chat/controllers/chatmodelcontrol/chatModelControlReconcileController.ts';
import { presentChatModelMenu, transitionChatModelMenuView, type ChatModelMenuPresentation } from '@pages/chat/controllers/chatmodelcontrol/chatModelMenuLayoutController.ts';
import type { ChatModelMenuKeyboardHost } from '@pages/chat/controllers/chatmodelcontrol/chatModelMenuKeyboardController.ts';
import { toTrimmedStringOrNull } from '@core/normalize.ts';

const CHAT_INPUT_WRAPPER_SELECTOR = '.chat-input-wrapper';

interface ChatModelControlRenderHost extends PageDomOwnerHost {
    pageContext: { sanitizer: SanitizerApi };
    getCachedIcon(name: IconName, options?: IconOptions): TrustedHtml;
    models: ModelData[];
    modelIndex: Map<string, ModelData>;
    modelStreamHasPayload: boolean;
    recipientName?(): string | null;
    hasSelectableModels(): boolean;
    getCurrentConversation(): Conversation | null;
    isConversationExecuting(conversationId: string): boolean;
    resolveChatModelControlRoots(): HTMLElement[];
    resolveModelControlOverlayBoundary(): HTMLElement | null;
    resolveEffectiveModels(): EffectiveModels;
}

type ChatModelControlRenderState = {
    nextOpenMenu: ModelControlMenuOpenState;
    effectiveModels: EffectiveModels;
    isExecuting: boolean;
    authorityLock: ConversationAuthorityLock | null;
    menuSearchQuery: string;
    peopleAvailable: boolean;
};

class ChatModelControlRenderController {
    readonly #host: ChatModelControlRenderHost;
    readonly #menuHost: ChatModelMenuKeyboardHost;
    #presentation: ChatModelMenuPresentation | null = null;

    constructor(host: ChatModelControlRenderHost, menuHost: ChatModelMenuKeyboardHost) {
        this.#host = host;
        this.#menuHost = menuHost;
    }

    dispose(): void {
        this.#closeMenu(false);
    }

    render(openMenu: ModelControlMenuOpenState, menuSearchQuery: string, peopleAvailable: boolean): ModelControlMenuOpenState {
        const state = this.#resolveRenderState(openMenu, menuSearchQuery, peopleAvailable);
        for (const root of this.#host.resolveChatModelControlRoots()) this.#renderRoot(root, state);
        if (state.nextOpenMenu === null) this.#closeMenu(true);
        return state.nextOpenMenu;
    }

    openMenuElement(): HTMLElement | null {
        return this.#presentation?.menu ?? null;
    }

    transitionMenuView(target: 'models' | 'users', commit: () => void): void {
        const menu = this.#presentation?.menu;
        if (menu) transitionChatModelMenuView(menu, target, commit);
        else commit();
    }

    isScopeAtInlineEnd(scope: ModelControlScope): boolean {
        return this.#queryScopeSlots(scope).some((slots) => Math.max(0, slots.scrollWidth - slots.clientWidth) - readScrollInlineStart(slots) <= 1);
    }

    scrollScopeToInlineEnd(scope: ModelControlScope): void {
        for (const slots of this.#queryScopeSlots(scope)) {
            const animations = Array.from(slots.children).flatMap((slot) => slot.getAnimations());
            const scrollToEnd = (): void => {
                if (!slots.isConnected) return;
                const maximumScroll = Math.max(0, slots.scrollWidth - slots.clientWidth);
                if (maximumScroll > 0) scrollToInlineStart(slots, maximumScroll, 'smooth');
            };
            if (animations.length === 0) scrollToEnd();
            else
                terminateHandledPromise(
                    waitForElementAnimations(slots, { ensureStarted: false, animations }).then(scrollToEnd, (error) => {
                        if (!isAbortError(error)) errorHandler.warn('ChatModelControl', 'Model slot motion did not complete', ensureError(error));
                    })
                );
        }
    }

    isCurrentConversationExecuting(): boolean {
        const conversationId = normalizeConversationId(this.#host.getCurrentConversation()?.id ?? null);
        return conversationId ? this.#host.isConversationExecuting(conversationId) : false;
    }

    #queryScopeSlots(scope: ModelControlScope): HTMLElement[] {
        return this.#host
            .resolveChatModelControlRoots()
            .filter((root) => requireChatModelControlScopeFromRoot(root) === scope)
            .map((root) => {
                const slots = dom.resolve(CHAT_MODEL_SLOTS_SELECTOR, root);
                if (!(slots instanceof HTMLElement)) throw new Error('Chat model controls require rendered model slots');
                return slots;
            });
    }

    #resolveRenderState(openMenu: ModelControlMenuOpenState, menuSearchQuery: string, peopleAvailable: boolean): ChatModelControlRenderState {
        const isExecuting = this.isCurrentConversationExecuting();
        const effectiveModels = this.#host.resolveEffectiveModels();
        const authorityLock = resolveConversationAuthorityLock(this.#host.getCurrentConversation());
        const effectiveCount = (toTrimmedStringOrNull(effectiveModels.primary) ? 1 : 0) + effectiveModels.comparison.length;
        const nextOpenMenu = isExecuting || authorityLock !== null || (openMenu !== null && (openMenu.slotIndex < 0 || openMenu.slotIndex >= Math.max(effectiveCount, 1))) ? null : openMenu;
        return { nextOpenMenu, effectiveModels, isExecuting, authorityLock, menuSearchQuery: nextOpenMenu === null ? '' : menuSearchQuery, peopleAvailable };
    }

    #renderRoot(root: HTMLElement, state: ChatModelControlRenderState): void {
        const scope = requireChatModelControlScopeFromRoot(root);
        const host = this.#host;
        const markup = renderChatModelControlMarkup({ scope, sanitizer: host.pageContext.sanitizer, getCachedIcon: (name, options) => host.getCachedIcon(name, options), models: host.models, modelIndex: host.modelIndex, modelStreamHasPayload: host.modelStreamHasPayload, hasSelectableModels: host.hasSelectableModels(), recipientName: host.recipientName?.() ?? null, effectiveModels: state.effectiveModels, isExecuting: state.isExecuting, authorityLock: state.authorityLock, openMenu: state.nextOpenMenu, menuSearchQuery: state.menuSearchQuery, peopleAvailable: state.peopleAvailable });
        const nextControl = parseSingleRootElement({ documentRef: root.ownerDocument, html: markup, context: root });
        if (!(nextControl instanceof HTMLElement)) throw new Error('Chat model control render output requires a single HTMLElement root');
        const nextMenu = dom.resolve(CHAT_MODEL_OPEN_MENU_SELECTOR, nextControl);
        nextMenu?.remove();
        const current = dom.resolve(CHAT_MODEL_CONTROL_SELECTOR, root);
        const control = current instanceof HTMLElement ? current : nextControl;
        if (control === nextControl) dom.appendChild(root, nextControl);
        else reconcileChatModelControl(control, nextControl);
        const presentation = this.#presentation;
        const ownsMenu = presentation !== null && control.contains(presentation.menu);
        const trigger = nextMenu instanceof HTMLElement && state.nextOpenMenu !== null ? this.#resolveTrigger(control, state.nextOpenMenu.slotIndex) : null;
        if (ownsMenu && trigger === presentation.trigger && nextMenu instanceof HTMLElement) {
            reconcileChatModelMenu(presentation.menu, nextMenu);
            return;
        }
        if (ownsMenu) this.#closeMenu(true);
        if (nextMenu instanceof HTMLElement && trigger !== null && state.nextOpenMenu !== null) this.#openMenu(control, nextMenu, trigger, scope);
    }

    #openMenu(control: HTMLElement, menu: HTMLElement, trigger: HTMLElement, scope: ModelControlScope): void {
        this.#closeMenu(true);
        dom.appendChild(control, menu);
        this.#presentation = presentChatModelMenu({ menu, trigger, scope, boundary: this.#resolveBoundary(scope), keyboard: this.#menuHost, lost: () => this.#menuHost.close() });
    }

    #closeMenu(animate: boolean): void {
        const presentation = this.#presentation;
        this.#presentation = null;
        presentation?.dispose(animate);
    }

    #resolveBoundary(scope: ModelControlScope): HTMLElement | null {
        if (scope === 'composer') return this.#host.pageDom.optionalHTMLElement('.chat-conversation-header');
        if (scope === 'empty-state') return this.#host.pageDom.query(CHAT_INPUT_WRAPPER_SELECTOR).find((candidate): candidate is HTMLElement => candidate instanceof HTMLElement) ?? null;
        return scope === 'configuration' ? this.#host.resolveModelControlOverlayBoundary() : null;
    }

    #resolveTrigger(control: HTMLElement, slotIndex: number): HTMLElement | null {
        const selector = `.chat-model-control-primary[data-slot-index="${String(slotIndex)}"], .chat-model-slot[data-slot-index="${String(slotIndex)}"]`;
        const trigger = dom.resolveAll(selector, control).find((candidate) => candidate.closest(PRESENCE_EXITING_SELECTOR) === null);
        return trigger instanceof HTMLElement ? trigger : null;
    }
}

export { ChatModelControlRenderController };
export type { ChatModelControlRenderHost };
