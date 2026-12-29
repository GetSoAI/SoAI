/* SoAI - Standalone select command menus [frontend/assets/ts/core/ui/dropdown/selectPicker.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, removeWithPresence, setPresenceHidden } from '@core/animations/presence/public.ts';
import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { setBackDismissal } from '@core/backDismissal.ts';
import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { bindMenuDismissal } from '@core/menuDismissal.ts';
import { canFocusPageActionsControl } from '@core/pageActionsMenuInteraction.ts';
import { scrollElementIntoView } from '@core/scroll.ts';
import { hideCommandMenuPopover, observeCommandMenuViewport, positionCommandMenu, showCommandMenuPopover } from '@core/ui/commandMenuViewport.ts';
import { createSelectPickerSearch } from '@core/ui/dropdown/selectPickerSearch.ts';
import { pendingFlagImages } from '@core/ui/dropdown/flagSelect.ts';
import { commitMenuOption, createMenuOptions, isSearchKey, navigateMenuOptions, optionForButton, preferredOption, syncMenuOptions, type MenuOptions } from '@core/ui/dropdown/selectMenuOptions.ts';

interface Picker extends MenuOptions {
    menu: HTMLDivElement;
    search: ReturnType<typeof createSelectPickerSearch> | null;
    release: AbortController;
    opened: boolean;
    previousControls: string | null;
    previousExpanded: string | null;
}

const isDropdown = (target: EventTarget | null): target is HTMLSelectElement => target instanceof HTMLSelectElement && !target.multiple && target.size <= 1;

export const bindSelectPickers = (documentRef: Document): (() => void) => {
    let active: Picker | null = null;
    const exiting = new Map<HTMLSelectElement, Picker>();
    const detach = (menu: HTMLDivElement): void => {
        setPresenceHidden(menu, true, { animate: false });
        removeWithPresence(menu);
    };
    const close = (restoreFocus: boolean, animate = true): void => {
        if (!active) return;
        const { select, release, previousControls, previousExpanded, menu, options, opened } = active;
        const closing = active;
        if (opened) exiting.set(select, closing);
        active = null;
        release.abort();
        setBackDismissal(menu, null);
        if (previousControls === null) select.removeAttribute('aria-controls');
        else select.setAttribute('aria-controls', previousControls);
        if (previousExpanded === null) select.removeAttribute('aria-expanded');
        else select.setAttribute('aria-expanded', previousExpanded);
        menu.removeAttribute('id');
        if (menu !== options) options.removeAttribute('id');
        if (opened) {
            hideCommandMenuPopover(menu, animate && menu.isConnected, () => {
                if (exiting.get(select) === closing) exiting.delete(select);
                detach(menu);
            });
        } else detach(menu);
        if (restoreFocus && canFocusPageActionsControl(select)) select.focus({ preventScroll: true });
    };

    const focus = (button: Element | null, initial = false): void => {
        if (!(button instanceof HTMLButtonElement)) return;
        button.focus({ preventScroll: true });
        scrollElementIntoView(button, { behavior: initial || isReducedAnimationScope(documentRef) ? 'instant' : 'smooth' });
    };

    const open = async (select: HTMLSelectElement, key?: KeyboardEvent): Promise<void> => {
        const same = active?.select === select;
        close(same);
        if (same || !canFocusPageActionsControl(select)) return;
        select.focus({ preventScroll: true });
        const previous = exiting.get(select);
        const choice = previous ?? createMenuOptions(select);
        const { options } = choice;
        if (!syncMenuOptions(choice)) return;
        exiting.delete(select);
        const placeholder = select.dataset['pickerSearch'];
        const search = previous?.search ?? (placeholder ? createSelectPickerSearch(choice, placeholder) : null);
        const menu = search?.menu ?? options;
        menu.className = 'soai-dropdown-menu command-menu';
        menu.id = 'soai-select-picker';
        menu.popover = 'manual';
        menu.setAttribute('data-presence-visual-only', '');
        if (search) {
            menu.classList.add('command-menu--search');
            options.id = 'soai-select-results';
            options.scrollTop = 0;
            search.input.value = key && isSearchKey(key) ? key.key : '';
        }
        options.removeAttribute('aria-labelledby');
        const labelledBy = select.getAttribute('aria-labelledby');
        if (labelledBy) options.setAttribute('aria-labelledby', labelledBy);
        else options.setAttribute('aria-label', select.getAttribute('aria-label') || select.labels?.item(0)?.innerText.trim() || select.selectedOptions.item(0)?.label || select.name);
        const release = new AbortController();
        const picker: Picker = { ...choice, menu, search, prefix: '', release, opened: false, previousControls: select.getAttribute('aria-controls'), previousExpanded: select.getAttribute('aria-expanded') };
        const position = (): void => {
            if (active !== picker) return;
            if (!isDropdown(select) || !select.getClientRects().length || !positionCommandMenu(menu, select)) close(false);
        };
        const refresh = (): void => {
            if (active !== picker) return;
            if (!syncMenuOptions(picker)) {
                close(true);
                return;
            }
            search?.filter();
            position();
            const focused = documentRef.activeElement;
            if (active === picker && (!menu.contains(focused) || focused?.matches(':disabled, .u-hidden'))) {
                if (search) search.input.focus({ preventScroll: true });
                else focus(preferredOption(picker));
            }
        };
        const choose = (event: Event): void => {
            const button = event.target instanceof Element ? event.target.closest('button') : null;
            if (!button || button.classList.contains('u-hidden')) return;
            const option = optionForButton(picker, button);
            if (!option) return;
            event.stopPropagation();
            close(true);
            commitMenuOption(select, option);
        };
        const navigate = (event: Event): void => {
            if (!(event instanceof KeyboardEvent)) return;
            if (event.key !== 'Tab') event.stopPropagation();
            if (event.isComposing) return;
            if (search && event.target === search.input && event.key === 'Enter') {
                event.preventDefault();
                search.choose();
                return;
            }
            if (search && event.target === search.input && !['ArrowUp', 'ArrowDown', 'Escape', 'Tab'].includes(event.key)) return;
            if (event.key === 'Escape' || event.key === 'Tab') {
                if (event.key === 'Escape') event.preventDefault();
                close(true);
            } else focus(navigateMenuOptions(picker, event));
        };
        active = picker;
        try {
            bindMenuDismissal({ documentRef, elements: () => [menu, select], isOpen: () => active === picker, dismiss: () => close(false), signal: release.signal });
            for (let pending = pendingFlagImages(options); pending; pending = pendingFlagImages(options)) {
                await pending;
                if (active !== picker) return;
                if (!syncMenuOptions(picker)) {
                    close(false, false);
                    return;
                }
            }
            if (!isDropdown(select) || !canFocusPageActionsControl(select)) {
                close(false, false);
                return;
            }
            search?.filter();
            const owner = select.closest('.soai-dropdown-menu, .ui-modal, dialog, :fullscreen') ?? documentRef.body;
            insertWithPresence(owner, menu);
            showCommandMenuPopover(menu);
            picker.opened = true;
            position();
            if (active !== picker) return;
            select.setAttribute('aria-controls', options.id);
            select.setAttribute('aria-expanded', 'true');
            setBackDismissal(menu, () => close(true));
            bindEventGroup(
                [
                    { target: options, type: 'click', listener: choose },
                    { target: menu, type: 'keydown', listener: navigate },
                    { target: select, type: 'change', listener: refresh }
                ],
                release.signal
            );
            const stopPositioning = observeCommandMenuViewport(menu, position);
            const observer = new MutationObserver(refresh);
            const resize = new ResizeObserver(position);
            release.signal.addEventListener(
                'abort',
                () => {
                    stopPositioning();
                    observer.disconnect();
                    resize.disconnect();
                },
                { once: true }
            );
            resize.observe(select);
            observer.observe(select, { subtree: true, childList: true, characterData: true, attributes: true });
            if (search) {
                search.input.addEventListener(
                    'input',
                    () => {
                        search.filter();
                        options.scrollTop = 0;
                    },
                    { signal: release.signal }
                );
                search.input.focus({ preventScroll: true });
            } else focus(preferredOption(picker), true);
            if (!search && key && (key.key === 'Home' || key.key === 'End' || isSearchKey(key))) focus(navigateMenuOptions(picker, key));
        } catch (error) {
            if (active === picker) close(false, false);
            throw error;
        }
    };
    const activate = (event: Event): void => {
        const select = event.target;
        if (!isDropdown(select) || event.defaultPrevented) return;
        if (event instanceof KeyboardEvent && active?.select === select && !active.opened && (event.key === 'Escape' || event.key === 'Tab')) {
            if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
            }
            close(false, false);
            return;
        }
        if (event instanceof MouseEvent && event.button === 0) {
            event.preventDefault();
            if (event.type !== 'click') return;
        } else if (event instanceof KeyboardEvent && !(event.key === 'Enter' && (event.ctrlKey || event.metaKey)) && (['Enter', ' ', 'ArrowDown', 'ArrowUp', 'Home', 'End', 'F4'].includes(event.key) || isSearchKey(event))) {
            event.preventDefault();
            event.stopPropagation();
        } else return;
        void open(select, event instanceof KeyboardEvent ? event : undefined).catch((error) => errorHandler.error('SelectPicker', 'Unable to open the select menu', ensureError(error)));
    };
    const unbind = bindEventGroup(['mousedown', 'click', 'keydown'].map((type) => ({ target: documentRef, type, listener: activate, options: { capture: true } })));
    return () => {
        unbind();
        close(false, false);
        for (const choice of exiting.values()) detach(choice.menu);
        exiting.clear();
    };
};
