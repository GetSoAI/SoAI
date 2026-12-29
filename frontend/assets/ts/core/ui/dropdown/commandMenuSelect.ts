/* SoAI - Inline choices for native selects in command menus [frontend/assets/ts/core/ui/dropdown/commandMenuSelect.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { commitMenuOption, createMenuOptions, navigateMenuOptions, optionForButton, preferredOption, syncMenuOptions, type MenuOptions } from '@core/ui/dropdown/selectMenuOptions.ts';
import { pendingFlagImages } from '@core/ui/dropdown/flagSelect.ts';
import { setBackDismissal } from '@core/backDismissal.ts';
import { deferUntilPresenceEntersSettle, deferUntilPresenceExitsSettle, insertWithPresence, isPresenceAnimating, removeWithPresence, setPresenceHidden } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { findDescendantById } from '@core/dom/domResolver.ts';
import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { i18n } from '@core/i18n/index.ts';
import { canFocusPageActionsControl, focusFirstPageActionsControl } from '@core/pageActionsMenuInteraction.ts';
import { scrollElementIntoView } from '@core/scroll.ts';
import { getIconSync, isIconName } from '@core/ui/icons/iconservice/public.ts';
import { createIconSlot, setIconSlot } from '@core/ui/icons/view.ts';

const SELECT = ':scope > .dropdown-select > select:not([multiple])';
const HIDDEN_CONTROL = '.u-hidden, .u-invisible, [hidden], [aria-hidden="true"]';
const DISABLED_CONTROL = ':disabled, [aria-disabled="true"], [data-toggle-disabled="true"]';

const inlineControlFor = (menu: HTMLElement, select: HTMLSelectElement): HTMLElement => {
    const id = select.dataset['commandMenuInlineControl'];
    const control = id ? findDescendantById(menu, id) : null;
    return control instanceof HTMLElement ? control : select;
};

const resolveInlineCommandMenuFocus = (menu: HTMLElement, active: HTMLElement): HTMLElement => {
    const shell = active.closest('[data-command-menu-select]');
    const select = shell ? dom.resolve(':scope > select', shell) : null;
    return select instanceof HTMLSelectElement ? inlineControlFor(menu, select) : active;
};

interface Choice extends MenuOptions {
    shell: HTMLElement;
    trigger: HTMLButtonElement;
    icon: HTMLSpanElement;
    label: HTMLSpanElement;
}

const createChoice = (select: HTMLSelectElement): Choice => {
    const shell = select.parentElement;
    if (!shell || !select.id) throw new Error('Command menu select requires an identified control and a shell');
    const documentRef = select.ownerDocument;
    const trigger = documentRef.createElement('button');
    trigger.type = 'button';
    trigger.setAttribute('data-tooltip-overflow', 'text');
    trigger.className = 'command-menu__item command-menu__select-trigger';
    trigger.setAttribute('data-page-actions-menu-keep-open', 'true');
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    const icon = createIconSlot(documentRef, getIconSync('filter', { size: 18 }));
    const label = documentRef.createElement('span');
    label.dataset['buttonText'] = '';
    trigger.append(icon, label, createIconSlot(documentRef, getIconSync('chevron-down', { size: 16 }), { className: 'ui-icon command-menu__chevron' }));
    const choice = createMenuOptions(select);
    const { options } = choice;
    options.id = `${select.id}-options`;
    options.className = 'command-menu__choices';
    options.hidden = true;
    options.setAttribute('data-presence-collapse-size', '');
    options.dataset['pageActionsMenuKeepOpen'] = 'true';
    trigger.setAttribute('aria-controls', options.id);
    shell.dataset['commandMenuSelect'] = '';
    insertWithPresence(shell, trigger, null, false);
    insertWithPresence(shell, options, null, false);
    return { ...choice, shell, trigger, icon, label };
};

const syncChoice = (menu: HTMLElement, choice: Choice): void => {
    const { select, shell, trigger, icon, label, options } = choice;
    const selected = select.selectedOptions.item(0);
    const title = select.getAttribute('aria-label') || i18n.t('common.view');
    const display = dom.resolve('.dropdown-select__selection-label', shell)?.textContent?.trim() || selected?.label || title;
    const name = display === title ? title : `${title} · ${display}`;
    if (label.textContent !== display) label.textContent = display;
    if (trigger.getAttribute('aria-label') !== name) trigger.setAttribute('aria-label', name);
    if (options.getAttribute('aria-label') !== title) options.setAttribute('aria-label', title);
    const inline = inlineControlFor(menu, select);
    const hidden = shell.matches(HIDDEN_CONTROL) || select.matches(HIDDEN_CONTROL) || inline.matches(HIDDEN_CONTROL);
    shell.dataset['commandMenuSelect'] = hidden ? 'hidden' : '';
    const requestedIcon = selected?.dataset['commandMenuIcon'] ?? select.dataset['commandMenuIcon'] ?? 'filter';
    const iconName = isIconName(requestedIcon) ? requestedIcon : 'filter';
    if (icon.dataset['commandMenuIcon'] !== iconName) {
        setIconSlot(icon, getIconSync(iconName, { size: 18 }));
        icon.dataset['commandMenuIcon'] = iconName;
    }
    const hasEnabledOption = syncMenuOptions(choice);
    trigger.disabled = hidden || !hasEnabledOption || select.matches(DISABLED_CONTROL) || inline.matches(DISABLED_CONTROL);
};

const bindCommandMenuSelects = (menu: HTMLElement, onLayout: () => void): (() => void) => {
    const documentRef = menu.ownerDocument;
    const choices = new Map<HTMLSelectElement, Choice>();
    let active: Choice | null = null;
    let openingRevision = 0;
    const revealFocused = (element: HTMLElement): void => {
        if (!menu.inert && documentRef.activeElement === element) scrollElementIntoView(element);
    };
    const focusOption = (choice: Choice, option: HTMLElement): void => {
        option.focus({ preventScroll: true });
        const reveal = (): void => {
            if (active === choice && !isPresenceAnimating(choice.options)) revealFocused(option);
        };
        if (!deferUntilPresenceEntersSettle(choice.options, reveal)) reveal();
    };
    const close = (restoreFocus: boolean, animate = true): void => {
        if (!active) return;
        const choice = active;
        openingRevision += 1;
        setBackDismissal(choice.options, null);
        active = null;
        choice.trigger.setAttribute('aria-expanded', 'false');
        if (restoreFocus) choice.trigger.focus({ preventScroll: true });
        setPresenceHidden(choice.options, true, { animate });
        if (restoreFocus) {
            const reveal = (): void => revealFocused(choice.trigger);
            if (!deferUntilPresenceExitsSettle(choice.options, reveal)) reveal();
        }
    };
    const remove = (choice: Choice): void => {
        if (active === choice) close(false, false);
        setPresenceHidden(choice.trigger, true, { animate: false });
        setPresenceHidden(choice.options, true, { animate: false });
        removeWithPresence(choice.trigger);
        removeWithPresence(choice.options);
        delete choice.shell.dataset['commandMenuSelect'];
        choices.delete(choice.select);
    };
    const sync = (): void => {
        const focused = documentRef.activeElement;
        const focusOwner = Array.from(choices.values()).find((choice) => choice.trigger === focused || choice.options.contains(focused));
        for (const choice of choices.values()) {
            if (choice.select.parentElement !== choice.shell || choice.shell.parentElement !== menu) remove(choice);
        }
        for (const node of dom.resolveAll(SELECT, menu)) {
            if (!(node instanceof HTMLSelectElement) || node.size > 1 || !node.id) continue;
            const choice = choices.get(node) ?? createChoice(node);
            choices.set(node, choice);
            syncChoice(menu, choice);
        }
        if (active?.trigger.disabled) close(false, false);
        if (!(focused instanceof HTMLElement) || !focusOwner || (documentRef.activeElement === focused && canFocusPageActionsControl(focused))) return;
        if (active === focusOwner) {
            const option = canFocusPageActionsControl(focused) ? focused : preferredOption(active);
            if (option instanceof HTMLElement) focusOption(active, option);
        } else {
            focusFirstPageActionsControl(menu);
        }
    };
    const toggle = async (choice: Choice): Promise<void> => {
        const wasOpen = active === choice;
        close(wasOpen);
        if (wasOpen) return;
        syncChoice(menu, choice);
        if (choice.trigger.disabled) return;
        choice.prefix = '';
        active = choice;
        setBackDismissal(choice.options, () => close(true));
        const revision = openingRevision;
        try {
            for (let pending = pendingFlagImages(choice.options); pending; pending = pendingFlagImages(choice.options)) {
                await pending;
                if (active !== choice || revision !== openingRevision) return;
            }
            choice.trigger.setAttribute('aria-expanded', 'true');
            setPresenceHidden(choice.options, false);
            const selected = preferredOption(choice);
            if (selected instanceof HTMLElement) focusOption(choice, selected);
        } catch (error) {
            if (active === choice && revision === openingRevision) close(true, false);
            throw error;
        }
    };
    const click = (event: Event): void => {
        const target = event.target;
        if (!(event instanceof MouseEvent) || event.button !== 0 || !(target instanceof Element)) return;
        const button = target.closest('button');
        for (const choice of choices.values()) {
            if (button === choice.trigger) {
                if (!button.disabled) void toggle(choice).catch((error) => errorHandler.error('CommandMenuSelect', 'Unable to open the select options', ensureError(error)));
                return;
            }
        }
        if (!active) return;
        const choice = active;
        if (!choice.shell.contains(target)) {
            close(false);
            return;
        }
        if (!button) return;
        const option = optionForButton(choice, button);
        if (!option) return;
        close(true);
        commitMenuOption(choice.select, option);
        if (choices.has(choice.select)) syncChoice(menu, choice);
    };
    const keydown = (event: Event): void => {
        if (!(event instanceof KeyboardEvent) || !active || event.defaultPrevented) return;
        const choice = active;
        const focusedInChoice = event.target instanceof Node && choice.shell.contains(event.target);
        if (event.key === 'Escape') {
            event.preventDefault();
            event.stopPropagation();
            close(focusedInChoice);
        } else if (event.key === 'Tab') {
            close(focusedInChoice);
        } else if (focusedInChoice) {
            const button = navigateMenuOptions(choice, event);
            if (button) focusOption(choice, button);
        }
    };
    const observer = new MutationObserver((records) => {
        const relevant = records.some(({ type, target, addedNodes, removedNodes }) => {
            if (target instanceof Element && target.matches('select, option, optgroup, .dropdown-select__selection-label, [data-command-menu-view-toggle]')) return true;
            if (target === menu) return [...addedNodes, ...removedNodes].some((node) => node instanceof Element && node.matches('.dropdown-select, [data-command-menu-view-toggle]'));
            return target instanceof Element && target.matches('.dropdown-select') && (type === 'attributes' || [...addedNodes, ...removedNodes].some((node) => node instanceof HTMLSelectElement));
        });
        if (relevant) {
            sync();
            onLayout();
        }
    });
    let disposeEvents: (() => void) | undefined;
    const cleanup = (): void => {
        observer.disconnect();
        disposeEvents?.();
        for (const choice of choices.values()) remove(choice);
    };
    try {
        sync();
        observer.observe(menu, { subtree: true, childList: true, attributes: true, attributeFilter: ['class', 'disabled', 'hidden', 'selected', 'aria-disabled', 'aria-hidden', 'aria-label', 'data-toggle-disabled', 'data-current-sort-column', 'data-country-code', 'data-flag-language-code', 'label'] });
        disposeEvents = bindEventGroup([
            { target: menu, type: 'click', listener: click },
            { target: menu, type: 'keydown', listener: keydown, options: { capture: true } },
            { target: menu, type: 'change', listener: sync }
        ]);
    } catch (error) {
        const failures = [ensureError(error)];
        runCleanupStepCollectingFailure(cleanup, failures);
        throwCollectedCleanupFailures(failures);
    }
    return cleanup;
};

export { bindCommandMenuSelects, resolveInlineCommandMenuFocus };
