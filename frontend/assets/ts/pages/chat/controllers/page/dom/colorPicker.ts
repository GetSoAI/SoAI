/* SoAI - Conversation actions using the shared page menu [frontend/assets/ts/pages/chat/controllers/page/dom/colorPicker.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, removeWithPresence } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { i18n } from '@core/i18n/index.ts';
import { PageActionsMenuManager } from '@core/pageActionsMenu.ts';
import { focusFirstPageActionsControl } from '@core/pageActionsMenuInteraction.ts';
import { isProtectedEmptyConversation, type ChatColorToolkit } from '@features/chat/public.ts';
import type { ChatPageColorPickerHost } from '@pages/chat/controllers/page/dom/contracts.ts';
import type { ChatViewStateHost } from '@pages/chat/state/ChatViewStateManager.ts';

const hideConversationColorPicker = (host: ChatViewStateHost, animate = true): void => {
    const picker = host.viewState.activeColorPickerElement;
    const manager = host.viewState.activeColorPickerManager;
    host.viewState.activeColorPickerConversationId = null;
    host.viewState.activeColorPickerElement = null;
    const row = picker?.closest('.conversation-item');
    if (row) {
        if (picker?.contains(picker.ownerDocument.activeElement)) {
            const trigger = dom.resolve('.color-picker-trigger', row);
            if (trigger instanceof HTMLElement) trigger.focus({ preventScroll: true });
        }
    }
    manager?.hide(animate);
};

const showConversationColorPicker = (host: Pick<ChatPageColorPickerHost, 'viewState' | 'conversationState' | 'isConversationExecuting'>, colors: ChatColorToolkit, conversationItem: HTMLElement, conversationId: string): void => {
    const row = conversationItem.closest('.conversation-item');
    if (!(row instanceof HTMLElement)) throw new Error('Conversation row is required');
    const actions = dom.resolve('.conversation-item-actions', row);
    if (!(actions instanceof HTMLElement)) throw new Error('Conversation actions are required');
    const conversation = host.conversationState.conversations.get(conversationId);
    const participant = host.conversationState.peopleRows?.find((entry) => entry.key === conversationId);
    if (!conversation && !participant) throw new Error('Conversation is required');
    const picker = participant ? colors.renderPicker(participant.color ?? null, participant.favorite, false, false, true) : colors.renderPicker(conversation?.color ?? null, conversation?.isFavorite === true, host.isConversationExecuting(conversationId), isProtectedEmptyConversation(host.conversationState.conversations, conversationId, i18n.t('chat.conversation.newTitle')));
    hideConversationColorPicker(host, false);
    insertWithPresence(actions, picker);
    const manager = new PageActionsMenuManager({
        host: { on: (target, type, listener, options) => bindEventGroup([{ target, type, listener, options }]) },
        alwaysDropdown: true,
        selectors: { wrapper: '.conversation-item-actions', trigger: '.color-picker-trigger', menu: '[data-conversation-actions]' },
        onBeforeShow: (menuManager) => {
            host.viewState.activeColorPickerConversationId = conversationId;
            host.viewState.activeColorPickerElement = picker;
            host.viewState.activeColorPickerManager = menuManager;
        },
        onHide: (menuManager) => {
            const active = picker.ownerDocument.activeElement;
            const restoreFocus = picker.contains(active) || active === picker.ownerDocument.body;
            if (host.viewState.activeColorPickerElement === picker) {
                host.viewState.activeColorPickerConversationId = null;
                host.viewState.activeColorPickerElement = null;
            }
            if (host.viewState.activeColorPickerManager === menuManager) host.viewState.activeColorPickerManager = null;
            picker.classList.add('u-hidden');
            removeWithPresence(picker);
            menuManager.dispose();
            if (restoreFocus) {
                const trigger = dom.resolve('.color-picker-trigger', row);
                if (trigger instanceof HTMLElement) trigger.focus({ preventScroll: true });
            }
        }
    });
    if (!manager.initialize(row)) {
        manager.dispose();
        removeWithPresence(picker);
        throw new Error('Conversation actions menu could not initialize');
    }
    manager.show();
    picker.setAttribute('data-presence-atomic', '');
    focusFirstPageActionsControl(picker);
};

export { hideConversationColorPicker, showConversationColorPicker };
