/* SoAI - Markup builder for the unified chat model control surfaces [frontend/assets/ts/pages/chat/controllers/chatmodelcontrol/ChatModelControlWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PeopleMenuState } from '@pages/chat/controllers/chatmodelcontrol/PeopleMenuController.ts';
import { i18n } from '@core/i18n/index.ts';
import { windowIdentity } from '@core/runtime/windowIdentity.ts';
import type { SanitizerApi } from '@core/pagecontext/public.ts';
import { renderLabelAttributes, toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import type { ModelData } from '@core/types/modelTypes.ts';
import { renderDropdownChevron } from '@core/ui/dropdown/chevron.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import { CHAT_COMPARISON_MAX_EFFECTIVE_MODELS } from '@core/chat/comparisonModels.ts';
import { renderAuthorityLockMarkupAttributes, resolveAuthorityLockedControlLabels, type ConversationAuthorityControlLabels, type ConversationAuthorityLock } from '@core/chat/conversationAuthorityLock.ts';
import type { EffectiveModels } from '@pages/chat/controllers/chatmodelcontrol/chatModelControlStateManager.ts';
import { CHAT_MODEL_CONTROL_ACTION_ADD_MODEL, CHAT_MODEL_CONTROL_ACTION_SELECT_MODEL, renderChatModelMenu } from '@pages/chat/controllers/chatmodelcontrol/ChatModelControlMenuWidget.ts';
import { toTrimmedStringOrNull } from '@core/normalize.ts';

export const CHAT_MODEL_CONTROL_ACTION_TOGGLE_MENU = 'chat:model-control-toggle-menu';
export const CHAT_MODEL_CONTROL_ACTION_REMOVE_MODEL = 'chat:model-control-remove-model';
const MODEL_SLOT_PRESENCE_ATTRIBUTES = 'data-presence data-presence-atomic';

type ModelControlScope = 'sidebar' | 'composer' | 'empty-state' | 'configuration';

type ModelControlMenuOpenState = { scope: ModelControlScope; slotIndex: number; recipients?: PeopleMenuState | null } | null;

type ModelControlRenderArguments = {
    scope: ModelControlScope;
    sanitizer: SanitizerApi;
    getCachedIcon: (name: IconName, options?: IconOptions) => TrustedHtml;
    models: ModelData[];
    modelIndex: Map<string, ModelData>;
    modelStreamHasPayload: boolean;
    recipientName?: string | null;
    hasSelectableModels: boolean;
    effectiveModels: EffectiveModels;
    isExecuting: boolean;
    authorityLock: ConversationAuthorityLock | null;
    openMenu: ModelControlMenuOpenState;
    menuSearchQuery: string;
    peopleAvailable: boolean;
};

type ModelControlAvailability = Pick<ModelControlRenderArguments, 'isExecuting' | 'authorityLock'>;

const renderModelControlStateAttributes = (availability: ModelControlAvailability, nativeDisabled: boolean): string => {
    if (availability.authorityLock !== null) {
        return renderAuthorityLockMarkupAttributes(availability.authorityLock);
    }
    if (availability.isExecuting) {
        return 'aria-disabled="true" data-toggle-disabled="true"';
    }
    return nativeDisabled ? 'disabled' : '';
};

const resolveModelControlLabels = (availability: ModelControlAvailability, actionLabel: string): ConversationAuthorityControlLabels => resolveAuthorityLockedControlLabels(availability.authorityLock, actionLabel, availability.isExecuting ? i18n.t('chat.modelControl.executionDisabledTooltip') : actionLabel);

const resolveEffectiveModelIds = (effectiveModels: EffectiveModels): string[] => {
    const primary = toTrimmedStringOrNull(effectiveModels.primary);
    const comparison = effectiveModels.comparison.map((match) => toTrimmedStringOrNull(match)).filter((match): match is string => match !== null);
    return primary ? [primary, ...comparison] : [...comparison];
};

const resolveSelectedModelIdForSlot = (effectiveModels: EffectiveModels, slotIndex: number): string | null => {
    if (slotIndex === 0) {
        return toTrimmedStringOrNull(effectiveModels.primary);
    }
    const comparisonIndex = slotIndex - 1;
    const candidate = effectiveModels.comparison[comparisonIndex] ?? null;
    return toTrimmedStringOrNull(candidate);
};

const resolveIsMultiModel = (effectiveModels: EffectiveModels): boolean => {
    const ids = resolveEffectiveModelIds(effectiveModels);
    return ids.length > 1;
};

const buildMenuMarkup = (inputArguments: ModelControlRenderArguments & { slotIndex: number; selectedModelId: string | null }): string => {
    const isOpen = inputArguments.openMenu !== null && inputArguments.openMenu.scope === inputArguments.scope && inputArguments.openMenu.slotIndex === inputArguments.slotIndex;
    const primary = inputArguments.scope !== 'configuration' && resolveEffectiveModelIds(inputArguments.effectiveModels).length < 2;
    return renderChatModelMenu({
        scope: inputArguments.scope,
        slotIndex: inputArguments.slotIndex,
        getCachedIcon: inputArguments.getCachedIcon,
        models: inputArguments.models,
        modelIndex: inputArguments.modelIndex,
        modelStreamHasPayload: inputArguments.modelStreamHasPayload,
        recipientName: inputArguments.recipientName ?? null,
        hasSelectableModels: inputArguments.hasSelectableModels,
        effectiveModels: inputArguments.effectiveModels,
        selectedModelId: inputArguments.selectedModelId,
        menuSearchQuery: inputArguments.menuSearchQuery,
        recipients: primary && isOpen ? (inputArguments.openMenu?.recipients ?? null) : null,
        peopleAvailable: primary && inputArguments.peopleAvailable,
        open: isOpen
    }).html;
};

const resolveMissingSuffix = (inputArguments: { modelStreamHasPayload: boolean; modelIndex: Map<string, ModelData>; modelId: string | null }): string => {
    if (!inputArguments.modelStreamHasPayload) {
        return '';
    }
    const modelId = toTrimmedStringOrNull(inputArguments.modelId);
    if (!modelId) {
        return '';
    }
    if (inputArguments.modelIndex.has(modelId)) {
        return '';
    }
    return i18n.t('chat.modelControl.missingSuffix');
};

const renderSingleModelControls = (inputArguments: ModelControlRenderArguments): string => {
    const stringValue = inputArguments.sanitizer;
    const isMenuOpen = inputArguments.openMenu !== null && inputArguments.openMenu.scope === inputArguments.scope && inputArguments.openMenu.slotIndex === 0;
    const selectedModelId = resolveSelectedModelIdForSlot(inputArguments.effectiveModels, 0);
    const missingSuffix = resolveMissingSuffix({ modelStreamHasPayload: inputArguments.modelStreamHasPayload, modelIndex: inputArguments.modelIndex, modelId: selectedModelId });
    const modelLabel = selectedModelId ? `${inputArguments.modelIndex.get(selectedModelId)?.name ?? selectedModelId}${missingSuffix ? ` ${missingSuffix}` : ''}` : '';
    const label = inputArguments.recipientName ?? (selectedModelId ? i18n.t('chat.modelControl.configureModel', { model: modelLabel }) : i18n.t('chat.sidebar.selectModel'));
    const chevron = renderDropdownChevron(inputArguments.getCachedIcon, 'chat-model-control-primary-chevron');

    const primaryText = inputArguments.recipientName ? stringValue.html(inputArguments.recipientName) : selectedModelId ? stringValue.html(modelLabel) : stringValue.html(i18n.t('chat.sidebar.selectModel'));
    const primaryButton = `<button type="button" class="chat-model-control-primary ui-button${isMenuOpen ? ' is-open' : ''}" aria-haspopup="dialog" aria-expanded="${isMenuOpen ? 'true' : 'false'}" data-action="${CHAT_MODEL_CONTROL_ACTION_TOGGLE_MENU}" data-slot-index="0" ${inputArguments.scope === 'composer' ? 'data-presence-visual-only' : ''} ${renderLabelAttributes(resolveModelControlLabels(inputArguments, label))} ${renderModelControlStateAttributes(inputArguments, false)}>` + `<span class="chat-model-control-primary-text u-truncate">${primaryText}</span>` + `${chevron}` + `</button>`;

    const menu = isMenuOpen
        ? buildMenuMarkup({
              ...inputArguments,
              slotIndex: 0,
              selectedModelId
          })
        : '';

    return `<div class="chat-model-control chat-model-control--single" data-scope="${inputArguments.scope}">${primaryButton}${menu}</div>`;
};

const renderMultiModelControls = (inputArguments: ModelControlRenderArguments): string => {
    const animateSlotLayout = inputArguments.scope === 'composer' || inputArguments.scope === 'sidebar';
    const effective = resolveEffectiveModelIds(inputArguments.effectiveModels);
    const openMenu = inputArguments.openMenu;
    let openSlotIndex = -1;
    if (openMenu !== null && openMenu.scope === inputArguments.scope) {
        openSlotIndex = openMenu.slotIndex;
    }
    const isMenuOpenForScope = openSlotIndex >= 0;
    const slotIndex = openSlotIndex >= 0 && openSlotIndex < effective.length ? openSlotIndex : 0;
    const openSlotIndexNormalized = isMenuOpenForScope ? slotIndex : -1;

    const canAddModel = toTrimmedStringOrNull(inputArguments.effectiveModels.primary) !== null;
    const hasRoomForAnotherModel = effective.length < CHAT_COMPARISON_MAX_EFFECTIVE_MODELS;
    const addDisabled = !canAddModel || !hasRoomForAnotherModel;
    const addLabel = i18n.t('models.actions.addModel');
    const addIcon = inputArguments.getCachedIcon('add', { size: 18, strokeWidth: 2 }).html;

    const selectedSlotButtons = effective
        .map((modelId, index) => {
            const missingSuffix = resolveMissingSuffix({ modelStreamHasPayload: inputArguments.modelStreamHasPayload, modelIndex: inputArguments.modelIndex, modelId });
            const modelLabel = `${inputArguments.modelIndex.get(modelId)?.name ?? modelId}${missingSuffix ? ` ${missingSuffix}` : ''}`;
            const label = i18n.t('chat.modelControl.configureSlot', { index: index + 1, model: modelLabel });
            const isOpen = openSlotIndexNormalized === index;
            const cube = inputArguments.getCachedIcon('model-default', { size: 20, strokeWidth: 1.5 }).html;
            const removeLabel = i18n.t('chat.attachments.removeTooltip');
            const removeIcon = inputArguments.getCachedIcon('close', { size: 12, strokeWidth: 2.2 }).html;
            const slotButton = `<button type="button" class="chat-model-slot ui-icon-button${isOpen ? ' is-open' : ''}" aria-haspopup="dialog" aria-expanded="${isOpen ? 'true' : 'false'}" data-action="${CHAT_MODEL_CONTROL_ACTION_TOGGLE_MENU}" data-slot-index="${String(index)}" ${renderLabelAttributes(resolveModelControlLabels(inputArguments, label))} ${renderModelControlStateAttributes(inputArguments, false)}>` + `${cube}` + `</button>`;
            const removeButton = `<button type="button" class="chat-model-slot-remove ui-corner-badge ui-corner-badge--danger" data-action="${CHAT_MODEL_CONTROL_ACTION_REMOVE_MODEL}" data-slot-index="${String(index)}" ${renderLabelAttributes(resolveModelControlLabels(inputArguments, removeLabel))} ${renderModelControlStateAttributes(inputArguments, false)}>` + `${removeIcon}` + `</button>`;
            return `<div class="chat-model-slot-wrap" ${animateSlotLayout ? MODEL_SLOT_PRESENCE_ATTRIBUTES : ''}>${slotButton}${removeButton}</div>`;
        })
        .join('');
    const addSlotButton = hasRoomForAnotherModel && (inputArguments.hasSelectableModels || !windowIdentity.isDetachedContext()) ? `<button type="button" class="chat-model-slot chat-model-slot--placeholder ui-icon-button" data-action="${CHAT_MODEL_CONTROL_ACTION_ADD_MODEL}" data-slot-index="${String(effective.length)}" ${renderLabelAttributes(resolveModelControlLabels(inputArguments, addLabel))} ${renderModelControlStateAttributes(inputArguments, addDisabled)}>${addIcon}</button>` : '';
    const addSlot = addSlotButton ? `<div class="chat-model-slot-wrap chat-model-slot-wrap--placeholder" ${MODEL_SLOT_PRESENCE_ATTRIBUTES} ${animateSlotLayout ? '' : 'data-presence-visual-only'}>${addSlotButton}</div>` : '';
    const slotButtons = `${selectedSlotButtons}${addSlot}`;

    const selectedModelId = resolveSelectedModelIdForSlot(inputArguments.effectiveModels, slotIndex);

    const menuOpenState: ModelControlMenuOpenState = isMenuOpenForScope ? { scope: inputArguments.scope, slotIndex } : null;
    const menu = isMenuOpenForScope
        ? buildMenuMarkup({
              ...inputArguments,
              openMenu: menuOpenState,
              slotIndex,
              selectedModelId
          })
        : '';

    return `<div class="chat-model-control chat-model-control--multi" data-scope="${inputArguments.scope}"><div class="chat-model-slots">${slotButtons}</div>${menu}</div>`;
};

export const renderChatModelControlMarkup = (inputArguments: ModelControlRenderArguments): TrustedHtml => {
    if (resolveIsMultiModel(inputArguments.effectiveModels)) {
        return toTrustedUiHtml(renderMultiModelControls(inputArguments));
    }
    return toTrustedUiHtml(renderSingleModelControls(inputArguments));
};

const isChatModelControlAction = (action: string | undefined): boolean => {
    return action === CHAT_MODEL_CONTROL_ACTION_TOGGLE_MENU || action === CHAT_MODEL_CONTROL_ACTION_SELECT_MODEL || action === CHAT_MODEL_CONTROL_ACTION_ADD_MODEL || action === CHAT_MODEL_CONTROL_ACTION_REMOVE_MODEL;
};

export { CHAT_MODEL_CONTROL_ACTION_ADD_MODEL, CHAT_MODEL_CONTROL_ACTION_SELECT_MODEL, isChatModelControlAction };
export type { ModelControlScope, ModelControlMenuOpenState, EffectiveModels };
