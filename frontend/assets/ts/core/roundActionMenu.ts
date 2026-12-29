/* SoAI - Compact round action stacks [frontend/assets/ts/core/roundActionMenu.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { createHtmlFragment, serializeNodeToHtml } from '@core/dom/html.ts';
import { getMutationObserverCtor, requireDocument } from '@core/environment/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { PageActionsMenuManager } from '@core/pageActionsMenu.ts';
import { orderPageActionsMenu } from '@core/pageActionsMenuOrder.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { createIconSlot } from '@core/ui/icons/view.ts';

const colors = {
    delete: 'danger',
    stop: 'danger',
    success: 'success',
    'run-now': 'success',
    copy: 'primary',
    update: 'primary',
    clone: 'warning',
    alert: 'warning',
    violet: 'violet'
};

export const compactRoundActions = (group: HTMLElement | DocumentFragment, primaryPosition: 'start' | 'end' = 'start'): void => {
    const buttons = Array.from(group.children).filter((item): item is HTMLButtonElement => item instanceof HTMLButtonElement && item.matches('.ui-round-button:not(.u-hidden, [hidden])'));
    if (buttons.length === 0) return;
    const closeButtons = buttons.filter((button) => dom.resolve('[data-icon-name="close"]', button));
    const compact = buttons.length >= 3;
    const primary = closeButtons.find((button) => button.classList.contains('ui-round-button--modal-close')) ?? closeButtons[0] ?? buttons.find((button) => button.classList.contains('ui-round-button--delete')) ?? buttons[0];
    if (!primary) return;
    const documentRef = group.ownerDocument;
    const wrapper = documentRef.createElement('div');
    wrapper.className = compact ? 'round-action-menu' : 'round-action-menu u-hidden';
    wrapper.setAttribute('data-presence', '');
    wrapper.setAttribute('data-presence-atomic', '');
    wrapper.setAttribute('data-presence-visual-only', '');
    const trigger = documentRef.createElement('button');
    trigger.type = 'button';
    trigger.className = 'ui-round-button ui-round-button--inline ui-round-button--neutral';
    trigger.dataset['roundActionTrigger'] = '';
    trigger.setAttribute('aria-label', i18n.t('header.actions.moreActions'));
    trigger.setAttribute('aria-expanded', 'false');
    trigger.setAttribute('aria-haspopup', 'true');
    trigger.append(createIconSlot(documentRef, getIconSync('ellipsis', { size: 14 })));
    const menu = documentRef.createElement('div');
    menu.className = 'page-actions__menu';
    wrapper.append(trigger, menu);
    if (primaryPosition === 'end') primary.before(wrapper);
    else primary.after(wrapper);
    if (!compact) return;
    for (const button of buttons) {
        if (primary === button) continue;
        const variant = Object.entries(colors).find(([tone]) => button.classList.contains(`ui-round-button--${tone}`))?.[1] ?? 'neutral';
        for (const name of Array.from(button.classList)) if (name === 'ui-round-button' || name.startsWith('ui-round-button--')) button.classList.remove(name);
        button.classList.add('ui-button', 'page-actions__item', `ui-variant-${variant}`);
        const text = documentRef.createElement('span');
        text.dataset['buttonText'] = '';
        text.textContent = button.getAttribute('aria-label');
        button.append(text);
        menu.append(button);
    }
    orderPageActionsMenu(menu);
};

export const renderRoundActions = (html: string, primaryPosition: 'start' | 'end' = 'start'): string => {
    if (!html.includes('ui-round-button')) return html;
    const fragment = createHtmlFragment({ documentRef: requireDocument(), html });
    compactRoundActions(fragment, primaryPosition);
    return serializeNodeToHtml(fragment);
};

export const bindRoundActionMenus = (documentRef: Document): (() => void) => {
    let ownerObserver: MutationObserver | null = null;
    const manager = new PageActionsMenuManager({
        alwaysDropdown: true,
        selectors: { wrapper: ':scope > .round-action-menu', trigger: '[data-round-action-trigger]' },
        host: {
            on(target, type, listener, options): () => void {
                target.addEventListener(type, listener, options);
                return () => target.removeEventListener(type, listener, options);
            }
        }
    });
    const activate = (event: Event): void => {
        const trigger = event.target instanceof Element ? event.target.closest('[data-round-action-trigger]') : null;
        const group = trigger?.parentElement?.parentElement;
        const wrapper = trigger?.parentElement;
        if (!group || !wrapper) return;
        const menu = dom.resolve('.page-actions__menu', wrapper);
        if (!(menu instanceof HTMLElement)) return;
        menu.popover = 'manual';
        if (!manager.initialize(group, wrapper)) return;
        event.preventDefault();
        event.stopPropagation();
        ownerObserver?.disconnect();
        ownerObserver = null;
        manager.toggle();
        const record = wrapper.closest('[data-collection-id]');
        if (record?.parentElement && trigger?.getAttribute('aria-expanded') === 'true') {
            const Observer = getMutationObserverCtor();
            ownerObserver = new Observer(() => {
                if (record.isConnected && record.contains(wrapper) && wrapper.contains(menu) && trigger.getAttribute('aria-expanded') === 'true') return;
                ownerObserver?.disconnect();
                ownerObserver = null;
                manager.dispose();
            });
            ownerObserver.observe(record.parentElement, { childList: true });
            ownerObserver.observe(record, { childList: true, subtree: true });
        }
    };
    documentRef.addEventListener('click', activate, true);
    return () => {
        documentRef.removeEventListener('click', activate, true);
        ownerObserver?.disconnect();
        manager.dispose();
    };
};
