/* SoAI - Stable chat model control reconciliation and presence lifecycle [frontend/assets/ts/pages/chat/controllers/chatmodelcontrol/chatModelControlReconcileController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { replaceContentWithFade } from '@core/animations/contentReplacement.ts';
import { insertWithPresence, isPresenceExiting, reconcilePresenceList, removeWithPresence } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { reconcileNode } from '@core/dom/childNodeReconciliation.ts';
import { syncElementShell } from '@core/dom/patching.ts';
import { toTrustedUiHtml } from '@core/security/public.ts';
import { CHAT_MODEL_SLOTS_SELECTOR } from '@pages/chat/controllers/chatmodelcontrol/chatModelControlDomController.ts';
import { resolveMenuRows } from '@pages/chat/controllers/chatmodelcontrol/chatModelMenuKeyboardController.ts';

const PRESENCE_KEY_ATTRIBUTE = 'data-presence-key';
const KEYED_CONTAINER_SELECTOR = '[data-presence-keyed]';
const FADED_TEXT_SELECTOR = '[data-button-text], .chat-model-control-primary-text';
const PRESERVED_INPUT_ATTRIBUTES: ReadonlySet<string> = new Set(['value']);

const requirePair = (current: Element, next: Element, selector: string): [HTMLElement, HTMLElement] => {
    const currentMatch = dom.resolve(selector, current);
    const nextMatch = dom.resolve(selector, next);
    if (!(currentMatch instanceof HTMLElement) || !(nextMatch instanceof HTMLElement)) throw new Error(`Chat model menu reconciliation requires ${selector}`);
    return [currentMatch, nextMatch];
};

const resolvePresenceKey = (element: HTMLElement): string | null => element.getAttribute(PRESENCE_KEY_ATTRIBUTE);

const keyedChildren = (container: Element): Map<string, HTMLElement> => {
    const children = new Map<string, HTMLElement>();
    for (const child of Array.from(container.children)) {
        const key = child instanceof HTMLElement && !isPresenceExiting(child) ? resolvePresenceKey(child) : null;
        if (key !== null && child instanceof HTMLElement) children.set(key, child);
    }
    return children;
};

const longestIncreasingRun = (positions: readonly number[]): Set<number> => {
    const tails: number[] = [];
    const previous = new Array<number>(positions.length).fill(-1);
    positions.forEach((position, index) => {
        let low = 0;
        let high = tails.length;
        while (low < high) {
            const middle = (low + high) >> 1;
            if ((positions[tails[middle] ?? 0] ?? 0) < position) low = middle + 1;
            else high = middle;
        }
        if (low > 0) previous[index] = tails[low - 1] ?? -1;
        tails[low] = index;
    });
    const kept = new Set<number>();
    for (let index = tails.at(-1) ?? -1; index >= 0; index = previous[index] ?? -1) kept.add(index);
    return kept;
};

const exitMovedPresenceRows = (current: Element, next: Element): void => {
    const currentRows = keyedChildren(current);
    const nextRows = keyedChildren(next);
    const nextKeys = Array.from(nextRows.keys()).filter((key) => currentRows.has(key));
    const order = new Map(Array.from(currentRows.keys(), (key, index) => [key, index]));
    const kept = longestIncreasingRun(nextKeys.map((key) => order.get(key) ?? 0));
    nextKeys.forEach((key, index) => {
        const row = currentRows.get(key);
        const nextRow = nextRows.get(key);
        if (!row || !nextRow) return;
        if (!kept.has(index)) removeWithPresence(row);
        else if (row.matches(KEYED_CONTAINER_SELECTOR)) exitMovedPresenceRows(row, nextRow);
    });
};

const captureFadedText = (root: Element): Map<Element, string> => new Map(dom.resolveAll(FADED_TEXT_SELECTOR, root).map((element) => [element, element.textContent ?? '']));

const fadeChangedText = (previous: ReadonlyMap<Element, string>): void => {
    for (const [element, before] of previous) {
        const after = element.textContent ?? '';
        if (before === after || !element.isConnected || element.getClientRects().length === 0) continue;
        element.textContent = before;
        replaceContentWithFade(
            element,
            after,
            (value) => {
                element.textContent = value;
            },
            before
        );
    }
};

const collectSlots = (container: HTMLElement): Map<string, HTMLElement> => {
    const slots = new Map<string, HTMLElement>();
    for (const child of Array.from(container.children)) {
        if (!(child instanceof HTMLElement) || !child.classList.contains('chat-model-slot-wrap')) {
            throw new Error('Chat model slots require slot wrappers');
        }
        const button = dom.resolve('.chat-model-slot', child);
        const placeholder = child.classList.contains('chat-model-slot-wrap--placeholder');
        if (!(button instanceof HTMLButtonElement) || child.children.length !== (placeholder ? 1 : 2) || Array.from(child.children).some((control) => !(control instanceof HTMLButtonElement))) {
            throw new Error('Chat model slot wrappers require matching button controls');
        }
        const identity = placeholder ? 'placeholder' : button.getAttribute('data-slot-index');
        if (!identity || slots.has(identity)) {
            throw new Error('Chat model slots require unique slot identities');
        }
        slots.set(identity, child);
    }
    return slots;
};

const reconcileChatModelSlots = (currentContainer: HTMLElement, currentSlots: Map<string, HTMLElement>, nextSlots: Map<string, HTMLElement>): void => {
    for (const [identity, nextSlot] of nextSlots) {
        const currentSlot = currentSlots.get(identity);
        if (currentSlot) {
            insertWithPresence(currentContainer, currentSlot);
            syncElementShell({ target: currentSlot, source: nextSlot });
            for (let index = 0; index < nextSlot.children.length; index += 1) {
                const currentButton = currentSlot.children[index];
                const nextButton = nextSlot.children[index];
                if (!(currentButton instanceof HTMLElement) || !(nextButton instanceof HTMLElement)) {
                    throw new Error('Chat model slot reconciliation requires matching controls');
                }
                reconcileNode(currentButton, nextButton);
            }
        } else {
            insertWithPresence(currentContainer, nextSlot, identity === 'placeholder' ? null : (currentSlots.get('placeholder') ?? null));
        }
    }
    for (const [identity, currentSlot] of currentSlots) {
        if (!nextSlots.has(identity)) removeWithPresence(currentSlot);
    }
};

const reconcileChatModelControl = (currentControl: HTMLElement, nextControl: HTMLElement): void => {
    const currentContainer = dom.resolve(CHAT_MODEL_SLOTS_SELECTOR, currentControl);
    const nextContainer = dom.resolve(CHAT_MODEL_SLOTS_SELECTOR, nextControl);
    const currentPrimary = dom.resolve('.chat-model-control-primary', currentControl);
    const nextPrimary = dom.resolve('.chat-model-control-primary', nextControl);
    const currentSlots = currentContainer instanceof HTMLElement ? collectSlots(currentContainer) : new Map<string, HTMLElement>();
    const nextSlots = nextContainer instanceof HTMLElement ? collectSlots(nextContainer) : new Map<string, HTMLElement>();
    if (!(nextContainer instanceof HTMLElement) && !(nextPrimary instanceof HTMLButtonElement)) {
        throw new Error('Chat model controls require model slots or a primary button');
    }
    syncElementShell({ target: currentControl, source: nextControl });
    if (nextContainer instanceof HTMLElement) {
        if (currentContainer instanceof HTMLElement) {
            insertWithPresence(currentControl, currentContainer);
            syncElementShell({ target: currentContainer, source: nextContainer });
            reconcileChatModelSlots(currentContainer, currentSlots, nextSlots);
        } else {
            dom.appendChild(currentControl, nextContainer);
        }
        if (currentPrimary instanceof HTMLElement) removeWithPresence(currentPrimary);
        return;
    }
    if (nextPrimary instanceof HTMLButtonElement) {
        if (currentPrimary instanceof HTMLButtonElement) {
            insertWithPresence(currentControl, currentPrimary);
            const text = captureFadedText(currentPrimary);
            reconcileNode(currentPrimary, nextPrimary);
            fadeChangedText(text);
        } else {
            insertWithPresence(currentControl, nextPrimary);
        }
    }
    if (currentContainer instanceof HTMLElement) {
        currentContainer.setAttribute('data-presence-atomic', '');
        currentContainer.setAttribute('data-presence-visual-only', '');
        removeWithPresence(currentContainer);
    }
};

const reconcileChatModelMenu = (currentMenu: HTMLElement, nextMenu: HTMLElement): void => {
    const documentRef = currentMenu.ownerDocument;
    const focusedInside = currentMenu.contains(documentRef.activeElement);
    const focusedRow = documentRef.activeElement instanceof HTMLButtonElement ? resolveMenuRows(currentMenu).indexOf(documentRef.activeElement) : -1;
    for (const name of ['aria-label', 'data-menu-view']) {
        const value = nextMenu.getAttribute(name);
        if (value !== null && currentMenu.getAttribute(name) !== value) currentMenu.setAttribute(name, value);
    }
    const [currentSearch, nextSearch] = requirePair(currentMenu, nextMenu, '.chat-model-menu-search');
    syncElementShell({ target: currentSearch, source: nextSearch });
    const [currentInput, nextInput] = requirePair(currentSearch, nextSearch, '.chat-model-menu-search-input');
    syncElementShell({ target: currentInput, source: nextInput, preservedAttributeNames: PRESERVED_INPUT_ATTRIBUTES });
    const [currentView, nextView] = requirePair(currentMenu, nextMenu, '.chat-model-menu-view');
    exitMovedPresenceRows(currentView, nextView);
    const text = captureFadedText(currentView);
    const empty = dom.resolve(':scope > .chat-model-menu-empty', nextView);
    reconcilePresenceList({ list: currentView, rowsHtml: toTrustedUiHtml(nextView.innerHTML), emptyStateHtml: toTrustedUiHtml(empty?.outerHTML ?? ''), resolveRowKey: resolvePresenceKey, stripeRows: false });
    fadeChangedText(text);
    const active = documentRef.activeElement;
    const stranded = !(active instanceof HTMLElement) || !currentMenu.contains(active) || active.closest('[inert]') !== null || (active instanceof HTMLButtonElement && !resolveMenuRows(currentMenu).includes(active) && active.closest('.chat-model-menu-view') !== null);
    if (!focusedInside || !stranded) return;
    const rows = resolveMenuRows(currentMenu);
    (focusedRow < 0 ? currentInput : (rows[Math.min(focusedRow, rows.length - 1)] ?? currentInput)).focus({ preventScroll: true });
};

export { reconcileChatModelControl, reconcileChatModelMenu };
