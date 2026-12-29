/* SoAI - Chat model command menu placement, motion and presentation lifetime [frontend/assets/ts/pages/chat/controllers/chatmodelcontrol/chatModelMenuLayoutController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { replaceContentWithFade } from '@core/animations/contentReplacement.ts';
import { animatePresenceMorph, measurePresenceSize } from '@core/animations/presence/public.ts';
import { setBackDismissal } from '@core/backDismissal.ts';
import { dom } from '@core/dom/dom.ts';
import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { measureLayoutBox, measureUiViewport, type GeometryBox } from '@core/layout/elementGeometry.ts';
import { createMicrotaskScheduler } from '@core/primitives/microtaskScheduler.ts';
import { scrollElementToScrollerCenter } from '@core/scroll.ts';
import { hideCommandMenuPopover, observeCommandMenuViewport, positionCommandMenu, showCommandMenuPopover } from '@core/ui/commandMenuViewport.ts';
import { CHAT_MOBILE_SIDEBAR_BREAKPOINT_PX } from '@features/chat/public.ts';
import type { ModelControlScope } from '@pages/chat/controllers/chatmodelcontrol/ChatModelControlWidget.ts';
import { CHAT_MODEL_MENU_SEARCH_INPUT_SELECTOR } from '@pages/chat/controllers/chatmodelcontrol/ChatModelControlMenuSearchWidget.ts';
import { handleChatModelMenuKeyDown, resolvePreferredMenuRow, type ChatModelMenuKeyboardHost } from '@pages/chat/controllers/chatmodelcontrol/chatModelMenuKeyboardController.ts';

interface ChatModelMenuPresentation {
    readonly menu: HTMLElement;
    readonly trigger: HTMLElement;
    dispose(animate: boolean): void;
}

const clampMenuBounds = (bounds: GeometryBox, scope: ModelControlScope, boundary: HTMLElement | null): GeometryBox => {
    if (boundary === null) return bounds;
    const edge = measureLayoutBox(boundary, { uiViewportCoordinates: true }).bottom;
    const top = scope === 'composer' ? Math.max(bounds.top, edge) : bounds.top;
    const bottom = scope === 'composer' ? bounds.bottom : Math.min(bounds.bottom, edge);
    return { ...bounds, y: top, top, bottom, height: Math.max(0, bottom - top) };
};

const focusInitialMenuControl = (menu: HTMLElement, trigger: HTMLElement): void => {
    const input = dom.resolve(CHAT_MODEL_MENU_SEARCH_INPUT_SELECTOR, menu);
    const preferred = resolvePreferredMenuRow(menu);
    const list = dom.resolve('.chat-model-menu-list', menu);
    if (preferred?.getAttribute('aria-selected') === 'true' && list instanceof HTMLElement && list.contains(preferred)) scrollElementToScrollerCenter(list, preferred, { behavior: 'instant' });
    const target = measureUiViewport(trigger).width > CHAT_MOBILE_SIDEBAR_BREAKPOINT_PX ? input : preferred;
    if (target instanceof HTMLElement) target.focus({ preventScroll: true });
};

const presentChatModelMenu = (inputArguments: { menu: HTMLElement; trigger: HTMLElement; scope: ModelControlScope; boundary: HTMLElement | null; keyboard: ChatModelMenuKeyboardHost; lost(): void }): ChatModelMenuPresentation => {
    const { menu, trigger, scope, boundary } = inputArguments;
    const release = new AbortController();
    const place = (preservePlacement: boolean): boolean => positionCommandMenu(menu, trigger, { preservePlacement, alignment: 'start', clampBounds: (bounds) => clampMenuBounds(bounds, scope, boundary) }) || positionCommandMenu(menu, trigger, { preservePlacement, alignment: 'start' });
    const position = (): void => {
        if (!release.signal.aborted && !place(true)) inputArguments.lost();
    };
    const reportLost = createMicrotaskScheduler(() => inputArguments.lost(), { label: 'ChatModelMenu', isDisposed: () => release.signal.aborted });
    showCommandMenuPopover(menu);
    if (!place(false)) reportLost();
    const view = menu.ownerDocument.defaultView;
    if (!view) throw new Error('Chat model menu requires a document window');
    let frame: number | null = null;
    const schedule = (): void => {
        frame ??= view.requestAnimationFrame(() => {
            frame = null;
            position();
        });
    };
    const stopViewport = observeCommandMenuViewport(menu, position);
    const resize = new ResizeObserver(schedule);
    resize.observe(trigger);
    if (boundary !== null) resize.observe(boundary);
    const layoutRoot = trigger.closest('.chat-input-actions') ?? trigger.parentElement;
    const layout = new MutationObserver((records) => {
        if (records.some((record) => !menu.contains(record.target))) schedule();
    });
    if (layoutRoot !== null) layout.observe(layoutRoot, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'hidden', 'data-presence-state'] });
    bindEventGroup([{ target: menu, type: 'keydown', listener: (event) => event instanceof KeyboardEvent && handleChatModelMenuKeyDown(menu, event, inputArguments.keyboard) }], release.signal);
    setBackDismissal(menu, () => inputArguments.keyboard.close());
    focusInitialMenuControl(menu, trigger);
    return {
        menu,
        trigger,
        dispose(animate: boolean): void {
            if (release.signal.aborted) return;
            release.abort();
            stopViewport();
            resize.disconnect();
            layout.disconnect();
            if (frame !== null) view.cancelAnimationFrame(frame);
            setBackDismissal(menu, null);
            dom.removeClass(menu, 'is-open');
            for (const element of [menu, ...dom.resolveAll('[id]', menu)]) element.removeAttribute('id');
            if (menu.contains(menu.ownerDocument.activeElement) && trigger.isConnected) trigger.focus({ preventScroll: true });
            hideCommandMenuPopover(menu, animate && menu.isConnected, () => dom.remove(menu));
        }
    };
};

const transitionChatModelMenuView = (menu: HTMLElement, target: 'models' | 'users', commit: () => void): void => {
    const view = dom.resolve('.chat-model-menu-view', menu);
    if (!(view instanceof HTMLElement)) throw new Error('Chat model menu view transition requires a view');
    replaceContentWithFade(
        view,
        target,
        () => {
            if (!menu.isConnected) return;
            const from = measurePresenceSize(menu);
            view.setAttribute('data-presence-suspended', '');
            commit();
            const to = measurePresenceSize(menu);
            if (from && to) animatePresenceMorph(menu, from, to, { fadeChildren: false, preserveWrapping: true });
            menu.ownerDocument.defaultView?.requestAnimationFrame(() => view.removeAttribute('data-presence-suspended'));
            const list = dom.resolve('.chat-model-menu-list', menu);
            if (list instanceof HTMLElement) list.scrollTop = 0;
        },
        menu.dataset['menuView'] ?? null
    );
};

export { presentChatModelMenu, transitionChatModelMenuView };
export type { ChatModelMenuPresentation };
