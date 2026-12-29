/* SoAI - Chat model menu keyboard navigation across search, actions and options [frontend/assets/ts/pages/chat/controllers/chatmodelcontrol/chatModelMenuKeyboardController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { dom } from '@core/dom/dom.ts';
import { isRtl } from '@core/layout/direction.ts';
import { isSearchKey } from '@core/ui/dropdown/selectMenuOptions.ts';
import { scrollElementIntoView } from '@core/scroll.ts';
import { CHAT_MODEL_MENU_SEARCH_INPUT_SELECTOR } from '@pages/chat/controllers/chatmodelcontrol/ChatModelControlMenuSearchWidget.ts';

const MENU_ROW_SELECTOR = ':is(.chat-model-menu-nav, .chat-model-menu-list) .command-menu__item:not(:disabled, .u-hidden, [data-presence-state="exiting"])';

interface ChatModelMenuKeyboardHost {
    close(): void;
    back(): void;
}

const resolveMenuRows = (menu: HTMLElement): HTMLButtonElement[] => dom.resolveAll(MENU_ROW_SELECTOR, menu).filter((row): row is HTMLButtonElement => row instanceof HTMLButtonElement);

const focusMenuRow = (row: HTMLElement | null | undefined): void => {
    if (!row) return;
    row.focus({ preventScroll: true });
    scrollElementIntoView(row, { behavior: isReducedAnimationScope(row) ? 'instant' : 'smooth' });
};

const resolvePreferredMenuRow = (menu: HTMLElement): HTMLElement | null => {
    const rows = resolveMenuRows(menu);
    return rows.find((row) => row.getAttribute('aria-selected') === 'true') ?? rows.find((row) => row.getAttribute('role') === 'option') ?? rows[0] ?? null;
};

const handleChatModelMenuKeyDown = (menu: HTMLElement, event: KeyboardEvent, host: ChatModelMenuKeyboardHost): void => {
    if (event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
    const input = dom.resolve(CHAT_MODEL_MENU_SEARCH_INPUT_SELECTOR, menu);
    const target = event.target;
    const fromSearch = target === input;
    const rows = resolveMenuRows(menu);
    const index = target instanceof HTMLButtonElement ? rows.indexOf(target) : -1;
    const users = menu.dataset['menuView'] === 'users';
    const forward = isRtl(menu) ? 'ArrowLeft' : 'ArrowRight';
    const backward = isRtl(menu) ? 'ArrowRight' : 'ArrowLeft';
    const consume = (): void => {
        event.preventDefault();
        event.stopPropagation();
    };
    if (event.key === 'Escape') {
        consume();
        if (users) host.back();
        else host.close();
        return;
    }
    if (event.key === 'Tab') {
        host.close();
        return;
    }
    if (fromSearch) {
        if (event.key === 'ArrowDown') focusMenuRow(resolvePreferredMenuRow(menu));
        else if (event.key === 'ArrowUp') focusMenuRow(rows.at(-1));
        else if (event.key === 'Enter' && input instanceof HTMLInputElement && input.value.trim()) rows.find((row) => row.getAttribute('role') === 'option')?.click();
        else return;
        consume();
        return;
    }
    if (index < 0) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        const next = index + (event.key === 'ArrowDown' ? 1 : -1);
        if (next < 0 && input instanceof HTMLInputElement) input.focus({ preventScroll: true });
        else focusMenuRow(rows[Math.min(next, rows.length - 1)]);
    } else if (event.key === 'Home' || event.key === 'End') focusMenuRow(event.key === 'Home' ? rows[0] : rows.at(-1));
    else if (event.key === forward && target instanceof HTMLElement && target.dataset['recipientView'] === 'users') target.click();
    else if (event.key === backward && users) host.back();
    else {
        if (isSearchKey(event) && input instanceof HTMLInputElement) input.focus({ preventScroll: true });
        return;
    }
    consume();
};

export { handleChatModelMenuKeyDown, resolveMenuRows, resolvePreferredMenuRow };
export type { ChatModelMenuKeyboardHost };
