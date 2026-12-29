/* SoAI - Chat feature color toolkit [frontend/assets/ts/features/chat/ChatColorToolkit.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createHtmlFragment } from '@core/dom/html.ts';
import { i18n } from '@core/i18n/index.ts';
import type { HeaderActionVariant } from '@core/routing/pages/pagetypes/public.ts';
import { generateSecureId } from '@core/primitives/idGenerator.ts';
import { buildFilterMarkup, renderPageActionButton } from '@core/routing/pages/basepagelayout/view.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { BaseColorToolkit, COLOR_GROUPS, type ColorKey, type ColorToolkitConfig, type ColorToolkitHost, type ColorValueInput } from '@core/ui/colorToolkitBase.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import { CHAT_ACTIONS, type ChatActionId } from '@features/chat/chatActionIds.ts';

const CHAT_COLOR_CONFIG: ColorToolkitConfig = {
    cssPrefix: 'chat-color',
    pickerClassName: 'chat-conversation-color-picker',
    selectActionName: 'select-conversation-color',
    dataAttributeName: 'conversationColor',
    resolvePickerLabel: () => i18n.t('chat.colors.pickerLabel'),
    resolveOptionLabel: (key: ColorKey): string => {
        switch (key) {
            case 'none':
                return i18n.t('chat.colors.none');
            case 'red':
                return i18n.t('chat.colors.red');
            case 'yellow':
                return i18n.t('chat.colors.yellow');
            case 'purple':
                return i18n.t('chat.colors.purple');
            case 'green':
                return i18n.t('chat.colors.green');
            case 'blue':
                return i18n.t('chat.colors.blue');
            default: {
                const exhaustiveCheck: never = key;
                throw new Error(`Unhandled chat color label: ${String(exhaustiveCheck)}`);
            }
        }
    },
    errorMessage: 'Chat color toolkit requires host'
};

class ChatColorToolkit extends BaseColorToolkit {
    constructor(host: ColorToolkitHost) {
        super(host, CHAT_COLOR_CONFIG);
    }

    override renderPicker(selectedColor: ColorValueInput, isFavorite = false, exportDisabled = false, deleteDisabled = false, participant = false): HTMLDivElement {
        const documentRef = this.host.dom.getDocument();
        const picker = documentRef.createElement('div');
        picker.className = 'page-actions__menu';
        picker.dataset['conversationActions'] = '';
        picker.dataset['pageActionsMenuKeepOpen'] = 'true';
        picker.setAttribute('role', 'group');
        picker.tabIndex = -1;
        picker.setAttribute('aria-label', i18n.t('common.actions.actions'));
        const appendAction = (action: ChatActionId, label: string, icon: IconName, variant: HeaderActionVariant = 'ui-variant-neutral', disabled = false, pressed: boolean | null = null): void => {
            const markup = renderPageActionButton({
                type: 'button',
                content: uiHtml`${renderIconSlot(getIconSync(icon))}<span data-button-text>${label}</span>`,
                variant,
                ariaLabel: label,
                attributes: { 'data-action': action, disabled, 'aria-pressed': pressed === null ? null : String(pressed) }
            });
            const fragment = createHtmlFragment({ documentRef, html: markup.html });
            const button = fragment.firstElementChild;
            if (!(button instanceof HTMLButtonElement)) throw new Error('Conversation action must be a button');
            picker.append(fragment);
        };
        appendAction(CHAT_ACTIONS.START_CONVERSATION_RENAME, i18n.t('common.edit'), 'rename');
        if (!participant) appendAction(CHAT_ACTIONS.CLONE_CONVERSATION_ITEM, i18n.t('chat.conversation.cloneTitle'), 'copy', 'ui-variant-warning');
        appendAction(CHAT_ACTIONS.SELECT_CONVERSATION_ITEM, i18n.t('chat.conversation.selectTitle'), 'select');
        appendAction(CHAT_ACTIONS.TOGGLE_CONVERSATION_FAVORITE, isFavorite ? i18n.t('chat.colors.removeFavorite') : i18n.t('chat.colors.favorite'), 'star', isFavorite ? 'ui-variant-danger' : 'ui-variant-neutral', false, isFavorite);
        const colorVariants: Record<ColorKey, HeaderActionVariant> = { none: 'ui-variant-neutral', red: 'ui-variant-danger', yellow: 'ui-variant-warning', purple: 'ui-variant-violet', green: 'ui-variant-success', blue: 'ui-variant-primary' };
        const selected = this.normalize(selectedColor);
        const changeColor = i18n.t('chat.colors.changeColor');
        const filter = buildFilterMarkup({
            type: 'select',
            id: generateSecureId('conversation-color'),
            selectionPrefix: changeColor,
            attributes: { 'aria-label': this.config.resolvePickerLabel(), 'data-action': CHAT_ACTIONS.SELECT_CONVERSATION_COLOR, 'data-command-menu-icon': 'sketch', 'data-command-menu-option-icon': 'sketch' },
            options: COLOR_GROUPS.map(({ value }) => ({ value: value ?? '', label: this.getLabel(value), selected: selected === value, selectionLabel: changeColor, iconVariant: colorVariants[this.resolveKey(value)] }))
        });
        picker.append(createHtmlFragment({ documentRef, html: filter.html }));
        appendAction(CHAT_ACTIONS.EXPORT_CONVERSATION_ITEM, i18n.t('chat.header.export'), 'download', 'ui-variant-success', exportDisabled);
        appendAction(CHAT_ACTIONS.ARCHIVE_CONVERSATION, i18n.t('chat.conversation.archiveTitle'), 'archive');
        appendAction(CHAT_ACTIONS.DELETE_CONVERSATION, i18n.t('chat.conversation.deleteTitle'), 'delete', 'ui-variant-danger', deleteDisabled);
        return picker;
    }
}

export { ChatColorToolkit };
