/* SoAI - Chat model command menu markup with keyed presence rows [frontend/assets/ts/pages/chat/controllers/chatmodelcontrol/ChatModelControlMenuWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CHAT_COMPARISON_MAX_EFFECTIVE_MODELS } from '@core/chat/comparisonModels.ts';
import { i18n } from '@core/i18n/index.ts';
import { isModelEnabled } from '@core/models/chatModelAvailability.ts';
import { resolveModelIdentityMatch } from '@core/models/modelIdentity.ts';
import { resolveModelTypeLabel } from '@core/models/modelTypeLabel.ts';
import { windowIdentity } from '@core/runtime/windowIdentity.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttributes, uiHtml, type UiAttributeValue } from '@core/security/uiHtml.ts';
import type { ModelData } from '@core/types/modelTypes.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import { CHAT_ACTIONS } from '@features/chat/public.ts';
import { resolveChatModelStatusSuffix } from '@pages/chat/controllers/chatmodelscontroller/ChatModelMenuOptionGroupingWidget.ts';
import { buildChatModelMenuOptionGroups, isChatModelMenuEntryVisible, type ChatModelMenuOptionStatus } from '@pages/chat/controllers/chatmodelcontrol/ChatModelControlMenuOptionsWidget.ts';
import { renderChatModelMenuSearch, resolveChatModelMenuEmptyText } from '@pages/chat/controllers/chatmodelcontrol/ChatModelControlMenuSearchWidget.ts';
import type { EffectiveModels } from '@pages/chat/controllers/chatmodelcontrol/chatModelControlStateManager.ts';
import type { PeopleMenuState } from '@pages/chat/controllers/chatmodelcontrol/PeopleMenuController.ts';
import { toTrimmedStringOrNull } from '@core/normalize.ts';

const CHAT_MODEL_CONTROL_ACTION_SELECT_MODEL = 'chat:model-control-select-model';
const CHAT_MODEL_CONTROL_ACTION_ADD_MODEL = 'chat:model-control-add-model';
const PRESENCE_ROW: Readonly<Record<string, UiAttributeValue>> = { 'data-presence': true, 'data-presence-atomic': true };
const STATUS_LED_CLASS: Readonly<Record<ChatModelMenuOptionStatus, string>> = { loaded: 'status-led-green', available: 'status-led-grey', unavailable: 'status-led-orange' };

type ChatModelMenuRenderArguments = {
    scope: string;
    slotIndex: number;
    getCachedIcon: (name: IconName, options?: IconOptions) => TrustedHtml;
    models: ModelData[];
    modelIndex: Map<string, ModelData>;
    modelStreamHasPayload: boolean;
    recipientName: string | null;
    hasSelectableModels: boolean;
    effectiveModels: EffectiveModels;
    selectedModelId: string | null;
    menuSearchQuery: string;
    recipients: PeopleMenuState | null;
    peopleAvailable: boolean;
};

type MenuEntries = { html: TrustedHtml; visible: number };

const iconSlot = (inputArguments: ChatModelMenuRenderArguments, name: IconName, className = 'ui-icon'): TrustedHtml => renderIconSlot(inputArguments.getCachedIcon(name, { size: 18 }), { className });

const presenceClass = (className: string, hidden: boolean): string => (hidden ? `${className} u-hidden` : className);

const row = (attributes: Readonly<Record<string, UiAttributeValue>>, parts: { leading: TrustedHtml; text: string; trailing?: TrustedHtml; label?: string }): TrustedHtml => {
    return uiHtml`<button type="button" tabindex="-1"${uiAttributes({ class: 'command-menu__item', ...PRESENCE_ROW, ...attributes })}${renderLabelAttributes(parts.label ?? parts.text)}>${parts.leading}<span data-button-text>${parts.text}</span>${parts.trailing ?? EMPTY_UI_HTML}</button>`;
};

const heading = (key: string, text: string, hidden = false): TrustedHtml => uiHtml`<div aria-hidden="true"${uiAttributes({ class: presenceClass('command-menu__heading', hidden), ...PRESENCE_ROW, 'data-presence-key': key })}>${text}</div>`;

const statusLed = (status: ChatModelMenuOptionStatus): TrustedHtml => uiHtml`<span class="chat-model-menu-led" aria-hidden="true"><span class="status-led status-led-no-margin ${STATUS_LED_CLASS[status]}"></span></span>`;

const countEffectiveModels = (models: EffectiveModels): number => (toTrimmedStringOrNull(models.primary) ? 1 : 0) + models.comparison.length;

const renderNav = (inputArguments: ChatModelMenuRenderArguments, users: boolean): TrustedHtml => {
    const effectiveCount = countEffectiveModels(inputArguments.effectiveModels);
    if (effectiveCount > 1) {
        const slotLabel = i18n.t('chat.modelControl.slotLabel', { index: inputArguments.slotIndex + 1 });
        const typeLabel = resolveModelTypeLabel(inputArguments.selectedModelId ? (inputArguments.modelIndex.get(inputArguments.selectedModelId) ?? null) : null);
        return heading('slot', typeLabel ? `${slotLabel} · ${typeLabel}` : slotLabel);
    }
    if (users) return row({ 'data-action': CHAT_ACTIONS.MODEL_CONTROL_RECIPIENT, 'data-recipient-view': 'models', 'data-presence-key': 'back' }, { leading: iconSlot(inputArguments, 'chevron-left'), text: i18n.t('nav.models') });
    const rows: TrustedHtml[] = [];
    if (inputArguments.hasSelectableModels || !windowIdentity.isDetachedContext()) {
        const canCompare = effectiveCount < CHAT_COMPARISON_MAX_EFFECTIVE_MODELS && toTrimmedStringOrNull(inputArguments.effectiveModels.primary) !== null && !inputArguments.recipientName;
        rows.push(row({ 'data-action': CHAT_MODEL_CONTROL_ACTION_ADD_MODEL, 'data-presence-key': 'compare', disabled: inputArguments.hasSelectableModels && !canCompare }, { leading: iconSlot(inputArguments, 'add'), text: inputArguments.hasSelectableModels ? i18n.t('chat.modelControl.compareModels') : i18n.t('models.actions.addModel') }));
    }
    if (inputArguments.peopleAvailable) rows.push(row({ 'data-action': CHAT_ACTIONS.MODEL_CONTROL_RECIPIENT, 'data-recipient-view': 'users', 'data-presence-key': 'users' }, { leading: iconSlot(inputArguments, 'user'), text: i18n.t('settings.tabs.users'), trailing: iconSlot(inputArguments, 'chevron-right', 'ui-icon chat-model-menu-drill') }));
    return joinUiHtml(rows);
};

const renderModelEntries = (inputArguments: ChatModelMenuRenderArguments, check: TrustedHtml): MenuEntries => {
    const query = inputArguments.menuSearchQuery;
    const entries: TrustedHtml[] = [];
    let visible = 0;
    const selectedModelId = toTrimmedStringOrNull(inputArguments.selectedModelId);
    const selectedModel = selectedModelId ? resolveModelIdentityMatch(inputArguments.models, selectedModelId) : null;
    if (inputArguments.modelStreamHasPayload && selectedModelId && (selectedModel === null || !isModelEnabled(selectedModel))) {
        const label = selectedModel === null ? i18n.t('chat.modelControl.missingModel', { model: selectedModelId }) : `${selectedModel.name} ${resolveChatModelStatusSuffix(selectedModel)}`;
        const shown = isChatModelMenuEntryVisible(selectedModelId, query);
        visible += shown ? 1 : 0;
        entries.push(row({ class: presenceClass('command-menu__item chat-model-menu-option chat-model-menu-missing', !shown), role: 'option', 'aria-selected': 'true', disabled: true, 'data-search-index': selectedModelId, 'data-presence-key': 'missing' }, { leading: iconSlot(inputArguments, 'warning', 'ui-icon chat-model-menu-led'), text: label, trailing: check, label }));
    }
    for (const group of buildChatModelMenuOptionGroups({ models: inputArguments.models, selectedModelId })) {
        let shownInGroup = 0;
        const options = group.options.map((option) => {
            const shown = isChatModelMenuEntryVisible(option.searchIndex, query);
            shownInGroup += shown ? 1 : 0;
            return row({ class: presenceClass('command-menu__item chat-model-menu-option', !shown), role: 'option', 'aria-selected': String(option.selected), disabled: option.disabled, 'data-action': CHAT_MODEL_CONTROL_ACTION_SELECT_MODEL, 'data-model-id': option.id, 'data-slot-index': inputArguments.slotIndex, 'data-search-index': option.searchIndex, 'data-presence-key': `model:${option.id}` }, { leading: statusLed(option.status), text: option.name, trailing: check, label: option.label });
        });
        visible += shownInGroup;
        const groupHeading = group.label ? heading('heading', group.label, shownInGroup === 0) : EMPTY_UI_HTML;
        entries.push(uiHtml`<div role="group"${uiAttributes({ class: 'chat-model-menu-group', ...PRESENCE_ROW, 'aria-label': group.label || null, 'data-presence-keyed': true, 'data-presence-key': `group:${group.key}` })}>${groupHeading}${joinUiHtml(options)}</div>`);
    }
    return { html: joinUiHtml(entries), visible };
};

const renderPeopleEntries = (inputArguments: ChatModelMenuRenderArguments, recipients: PeopleMenuState): MenuEntries => ({
    html: joinUiHtml(recipients.people.map((person) => row({ class: 'command-menu__item chat-model-menu-option', role: 'option', 'aria-selected': 'false', 'data-action': CHAT_ACTIONS.MODEL_CONTROL_RECIPIENT, 'data-person-id': person.id, 'data-presence-key': `person:${String(person.id)}` }, { leading: iconSlot(inputArguments, 'user', 'ui-icon chat-model-menu-led'), text: person.username }))),
    visible: recipients.people.length
});

const renderChatModelMenu = (inputArguments: ChatModelMenuRenderArguments & { open: boolean }): TrustedHtml => {
    const recipients = inputArguments.recipients;
    const listId = `chat-model-menu-list-${inputArguments.scope}-${String(inputArguments.slotIndex)}`;
    const listLabel = recipients ? i18n.t('settings.tabs.users') : i18n.t('nav.models');
    const entries = recipients ? renderPeopleEntries(inputArguments, recipients) : renderModelEntries(inputArguments, iconSlot(inputArguments, 'check', 'ui-icon command-menu__check'));
    const loading = recipients ? recipients.busy : !inputArguments.modelStreamHasPayload;
    const emptyText = resolveChatModelMenuEmptyText(recipients !== null, inputArguments.menuSearchQuery);
    const emptyHidden = entries.visible > 0 || loading;
    const search = renderChatModelMenuSearch({ users: recipients !== null, query: inputArguments.menuSearchQuery, listId, busy: loading });
    const nav = uiHtml`<div class="chat-model-menu-nav" data-presence-keyed data-presence-key="nav">${renderNav(inputArguments, recipients !== null)}</div>`;
    const list = uiHtml`<div class="chat-model-menu-list" role="listbox"${uiAttributes({ id: listId, 'aria-label': listLabel, 'data-presence-keyed': true, 'data-presence-key': 'list' })}>${entries.html}</div>`;
    const empty = uiHtml`<div role="status"${uiAttributes({ class: presenceClass('chat-model-menu-empty', emptyHidden), ...PRESENCE_ROW, 'data-presence-key': 'empty' })}>${emptyText}</div>`;
    return uiHtml`<div role="dialog" popover="manual"${uiAttributes({ class: `chat-model-menu soai-dropdown-menu command-menu${inputArguments.open ? ' is-open' : ''}`, 'aria-label': i18n.t('chat.sidebar.selectModel'), 'data-presence': true, 'data-presence-atomic': true, 'data-presence-visual-only': true, 'data-menu-view': recipients ? 'users' : 'models' })}>${search}<div class="chat-model-menu-view">${nav}${list}${empty}</div></div>`;
};

export { CHAT_MODEL_CONTROL_ACTION_ADD_MODEL, CHAT_MODEL_CONTROL_ACTION_SELECT_MODEL, renderChatModelMenu };
export type { ChatModelMenuRenderArguments };
