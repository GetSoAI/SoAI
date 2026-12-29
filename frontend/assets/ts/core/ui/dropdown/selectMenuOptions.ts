/* SoAI - Shared command menu option rows and selection [frontend/assets/ts/core/ui/dropdown/selectMenuOptions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, isPresenceExiting, removeWithPresence, setPresenceHidden } from '@core/animations/presence/public.ts';
import { monotonicMs } from '@core/time/clock.ts';
import { dom } from '@core/dom/dom.ts';
import { syncOptionFlag } from '@core/ui/dropdown/flagSelect.ts';
import { getIconSync, isIconName } from '@core/ui/icons/iconservice/public.ts';
import { createIconSlot } from '@core/ui/icons/view.ts';

interface MenuOptions {
    select: HTMLSelectElement;
    options: HTMLDivElement;
    buttons: Map<HTMLOptionElement, HTMLButtonElement>;
    prefix: string;
    lastTyped: number;
}

const createMenuOptions = (select: HTMLSelectElement): MenuOptions => {
    const options = select.ownerDocument.createElement('div');
    options.setAttribute('role', 'listbox');
    options.setAttribute('data-presence', '');
    options.setAttribute('data-presence-atomic', '');
    options.toggleAttribute('data-command-menu-flags', select.parentElement?.classList.contains('dropdown-select--flag') === true);
    return { select, options, buttons: new Map(), prefix: '', lastTyped: 0 };
};

const optionForButton = (choice: MenuOptions, button: HTMLButtonElement): HTMLOptionElement | null => {
    if (button.disabled) return null;
    for (const [option, candidate] of choice.buttons) {
        if (button === candidate) return option;
    }
    return null;
};

const optionKey = (option: HTMLOptionElement): string => `${option.closest('optgroup')?.label ?? ''}\u0000${option.value}`;

const createOptionButton = (select: HTMLSelectElement, option: HTMLOptionElement): HTMLButtonElement => {
    const button = select.ownerDocument.createElement('button');
    button.type = 'button';
    button.className = 'command-menu__item';
    button.setAttribute('data-tooltip-overflow', 'text');
    button.tabIndex = -1;
    button.setAttribute('role', 'option');
    const optionIcon = option.dataset['commandMenuIcon'] ?? select.dataset['commandMenuOptionIcon'] ?? null;
    if (isIconName(optionIcon)) {
        const variant = option.dataset['iconVariant'] ?? '';
        button.append(createIconSlot(select.ownerDocument, getIconSync(optionIcon, { size: 18 }), { className: `ui-icon ${variant}` }));
    }
    const text = select.ownerDocument.createElement('span');
    text.dataset['buttonText'] = '';
    button.append(text, createIconSlot(select.ownerDocument, getIconSync('check', { size: 16 }), { className: 'ui-icon command-menu__check' }));
    return button;
};

const setAttributeIfChanged = (element: Element, name: string, value: string | null): void => {
    if (value === null) {
        if (element.hasAttribute(name)) element.removeAttribute(name);
    } else if (element.getAttribute(name) !== value) element.setAttribute(name, value);
};

const syncMenuOptions = ({ select, options, buttons }: MenuOptions): boolean => {
    const documentRef = select.ownerDocument;
    const active = documentRef.activeElement;
    const focused = active instanceof HTMLButtonElement && active.parentElement === options ? active : null;
    const focusedIndex = focused ? Array.from(options.children).indexOf(focused) : -1;
    const releaseFocus = (button: HTMLButtonElement): void => {
        if (button !== focused || documentRef.activeElement !== button) return;
        options.tabIndex = -1;
        options.focus({ preventScroll: true });
    };
    const available = Array.from(select.options).filter((option) => !option.hidden && !option.closest('optgroup[hidden]'));
    const showFlags = options.hasAttribute('data-command-menu-flags');
    const availableSet = new Set(available);
    const orphans = new Map<string, HTMLButtonElement[]>();
    for (const [option, button] of buttons) {
        if (availableSet.has(option)) continue;
        buttons.delete(option);
        const key = optionKey(option);
        orphans.set(key, [...(orphans.get(key) ?? []), button]);
    }
    const headings = new Map<string, HTMLElement[]>();
    for (const heading of dom.resolveAll(':scope > .command-menu__heading', options)) {
        if (!(heading instanceof HTMLElement)) continue;
        const key = heading.textContent ?? '';
        headings.set(key, [...(headings.get(key) ?? []), heading]);
    }
    const place = (node: HTMLElement, index: number): void => {
        const current = options.children.item(index);
        if (node.parentElement !== options) insertWithPresence(options, node, current, false);
        else if (current !== node) options.insertBefore(node, current);
    };
    let previousGroup: HTMLOptGroupElement | null = null;
    let index = 0;
    let hasEnabledOption = false;
    for (const option of available) {
        const group = option.closest('optgroup');
        if (group && group !== previousGroup) {
            let heading = headings.get(group.label)?.shift();
            if (!heading) {
                heading = select.ownerDocument.createElement('div');
                heading.className = 'command-menu__heading';
                heading.setAttribute('aria-hidden', 'true');
                heading.textContent = group.label;
            }
            place(heading, index);
            index += 1;
        }
        previousGroup = group;
        let button = buttons.get(option);
        if (!button) {
            button = orphans.get(optionKey(option))?.shift() ?? createOptionButton(select, option);
            buttons.set(option, button);
        }
        const text = dom.resolve('[data-button-text]', button);
        if (text && text.textContent !== option.label) text.textContent = option.label;
        if (showFlags) syncOptionFlag(option, button);
        setAttributeIfChanged(button, 'aria-label', group ? `${group.label} · ${option.label}` : null);
        const disabled = option.matches(':disabled');
        if (disabled) releaseFocus(button);
        if (button.disabled !== disabled) button.disabled = disabled;
        hasEnabledOption ||= !disabled;
        setAttributeIfChanged(button, 'aria-selected', String(option.selected || option.value === select.dataset['currentSortColumn']));
        place(button, index);
        index += 1;
    }
    for (const stale of headings.values()) for (const heading of stale) heading.remove();
    for (const stale of orphans.values()) {
        for (const button of stale) {
            releaseFocus(button);
            setPresenceHidden(button, true, { animate: false });
            removeWithPresence(button);
        }
    }
    if (documentRef.activeElement === options) {
        const rows = Array.from(options.children);
        const enabled = rows.filter((row): row is HTMLButtonElement => row instanceof HTMLButtonElement && !row.disabled && row.isConnected && !isPresenceExiting(row));
        const successor = enabled.find((row) => rows.indexOf(row) >= focusedIndex) ?? enabled.at(-1);
        if (successor) {
            successor.focus({ preventScroll: true });
            options.removeAttribute('tabindex');
        }
    }
    return hasEnabledOption;
};

const preferredOption = (choice: MenuOptions): Element | null => dom.resolve('[aria-selected="true"]:enabled', choice.options) ?? dom.resolve('[role="option"]:enabled', choice.options);

const commitMenuOption = (select: HTMLSelectElement, option: HTMLOptionElement): void => {
    if (!select.isConnected || select.matches(':disabled, [aria-disabled="true"], [data-toggle-disabled="true"]') || option.closest('select') !== select || option.matches(':disabled, [hidden], optgroup[hidden] option')) return;
    if (option.selected) return;
    select.selectedIndex = option.index;
    select.dispatchEvent(new Event('input', { bubbles: true }));
    select.dispatchEvent(new Event('change', { bubbles: true }));
};

const isSearchKey = (event: KeyboardEvent): boolean => event.key.length === 1 && event.key !== ' ' && !event.altKey && !event.ctrlKey && !event.metaKey && !event.isComposing;

const navigateMenuOptions = (choice: MenuOptions, event: KeyboardEvent): HTMLButtonElement | null => {
    const search = isSearchKey(event);
    if (!search && !['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return null;
    const buttons = dom.resolveAll('button:enabled:not(.u-hidden)', choice.options).filter((button): button is HTMLButtonElement => button instanceof HTMLButtonElement);
    if (!buttons.length) return null;
    event.preventDefault();
    const index = buttons.findIndex((button) => button === choice.options.ownerDocument.activeElement);
    if (search) {
        const now = monotonicMs();
        const key = event.key.toLocaleLowerCase();
        choice.prefix = (now - choice.lastTyped < 700 ? choice.prefix : '') + key;
        choice.lastTyped = now;
        const ordered = [...buttons.slice(index + 1), ...buttons.slice(0, index + 1)];
        const matches = (button: HTMLButtonElement): boolean => Boolean(button.textContent?.trim().toLocaleLowerCase().startsWith(choice.prefix));
        const current = buttons[index];
        if (choice.prefix.length > 1 && current && matches(current)) return current;
        const match = ordered.find(matches);
        if (match || choice.prefix === key) return match ?? null;
        choice.prefix = key;
        return ordered.find(matches) ?? null;
    }
    choice.prefix = '';
    if (event.key === 'Home') return buttons[0] ?? null;
    if (event.key === 'End') return buttons.at(-1) ?? null;
    const next = event.key === 'ArrowDown' ? index + 1 : Math.max(0, index) - 1;
    return buttons.at(next % buttons.length) ?? null;
};

export { commitMenuOption, createMenuOptions, isSearchKey, navigateMenuOptions, optionForButton, preferredOption, syncMenuOptions };
export type { MenuOptions };
