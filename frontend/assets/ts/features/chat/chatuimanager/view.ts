/* SoAI - Chat UI manager view updates and input control rendering [frontend/assets/ts/features/chat/chatuimanager/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { reconcileRepeatedElementChildrenFromTrustedHtml } from '@core/dom/childNodeReconciliation.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { getTooltipText, setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { CHAT_ICON_SIZE_MD, CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import { resolveComposerControlState, settleUserStoppedTurn, type ChatComposerControlState } from '@features/chat/chatuimanager/composerControlState.ts';
import { getComposerInput, getElement } from '@features/chat/chatuimanager/dom.ts';
import { updateAttachmentsPreview } from '@features/chat/chatuimanager/attachmentsPreview.ts';
import { resolveConversationAuthorityLock } from '@core/chat/conversationAuthorityLock.ts';
import type { ChatUIManagerContext } from '@features/chat/chatuimanager/types.ts';
import { isAgentModeRequiringTools } from '@features/chat/conversationsettings/mcpToolsActiveState.ts';
import { applyMcpToolsToggleButtonState } from '@features/chat/conversationsettings/mcpToolsToggleButtonState.ts';

export const COMPOSER_STOP_MODE_CLASS = 'is-stop-mode';

const executionIconsByButton = new WeakMap<HTMLElement, { send: string; stop: string; markup: TrustedHtml }>();

const renderExecutionControls = (context: ChatUIManagerContext, controlState: ChatComposerControlState): void => {
    const nextIsExecuting = controlState.isExecuting;
    const nextIsChatStreaming = controlState.isChatStreaming;
    syncHeaderToolsToggleButton(context, nextIsExecuting);
    context.dependencies.composition.updateExportButtonVisibility();

    const actionBtn = getElement(context, 'actionBtn');
    if (!actionBtn) {
        return;
    }

    const messagesArea = context.dependencies.optionalUI(CHAT_SELECTORS.MESSAGES_AREA);
    if (messagesArea instanceof HTMLElement) {
        context.dependencies.updateAttribute(messagesArea, 'data-chat-executing', nextIsExecuting ? 'true' : null);
    }
    const mode = nextIsExecuting && !nextIsChatStreaming && controlState.actionMode !== 'queue' && !controlState.isDispatchingInput ? 'send' : controlState.actionMode;
    context.dependencies.toggleClassName(actionBtn, COMPOSER_STOP_MODE_CLASS, mode === 'stop');
    syncAttributeValue(actionBtn, 'data-chat-action-mode', mode);
    if (mode === 'stop') {
        const hasConversation = context.dependencies.session.getCurrentConversationId() !== null;
        context.dependencies.updateProperty(actionBtn, 'disabled', !controlState.canStop || !hasConversation);
    } else if (nextIsExecuting) {
        const hasConversation = context.dependencies.session.getCurrentConversationId() !== null;
        const disabled = mode === 'steer' ? !nextIsChatStreaming || !hasConversation : mode === 'queue' ? !controlState.canQueue : true;
        context.dependencies.updateProperty(actionBtn, 'disabled', disabled);
    } else {
        context.dependencies.updateProperty(actionBtn, 'disabled', !controlState.canSend);
    }

    const sendIcon = context.dependencies.getCachedIcon('arrow-up', CHAT_ICON_SIZE_MD);
    const stopIcon = context.dependencies.getCachedIcon('stop', CHAT_ICON_SIZE_MD);
    let icons = executionIconsByButton.get(actionBtn);
    if (icons?.send !== sendIcon.html || icons.stop !== stopIcon.html) {
        icons = { send: sendIcon.html, stop: stopIcon.html, markup: toTrustedUiHtml(`<span class="ui-icon chat-action-icon chat-action-icon--send" aria-hidden="true">${sendIcon.html}</span><span class="ui-icon chat-action-icon chat-action-icon--stop" aria-hidden="true">${stopIcon.html}</span>`) };
        executionIconsByButton.set(actionBtn, icons);
    }
    reconcileRepeatedElementChildrenFromTrustedHtml({ target: actionBtn, html: icons.markup });

    const label = mode === 'stop' ? i18n.t('chat.input.stop') : mode === 'steer' ? i18n.t('chat.input.steer') : mode === 'queue' ? i18n.t('chat.input.queue') : mode === 'resume' ? i18n.t('chat.input.resumeQueue') : i18n.t('chat.input.send');
    if (getTooltipText(actionBtn) !== label) setTooltipText(actionBtn, label);
    syncAttributeValue(actionBtn, 'aria-label', label);
};

export function applyExecutionControls(context: ChatUIManagerContext): void {
    settleUserStoppedTurn(context);
    renderExecutionControls(context, resolveComposerControlState(context));
}

function syncHeaderToolsToggleButton(context: ChatUIManagerContext, isConversationExecuting: boolean): void {
    const toolsToggleButton = context.dependencies.optionalUI(CHAT_SELECTORS.TOOLS_TOGGLE_BTN);
    if (!(toolsToggleButton instanceof Element)) {
        return;
    }
    const conversation = context.dependencies.session.getCurrentConversation();
    const modelSettings = conversation?.modelSettings;
    const toolsEnabled = modelSettings?.mcp?.toolsEnabled === true;
    const modeRequiresTools = isAgentModeRequiringTools(modelSettings);
    applyMcpToolsToggleButtonState(toolsToggleButton, { toolsEnabled, modeRequiresTools, conversationExecuting: isConversationExecuting, authorityLock: resolveConversationAuthorityLock(conversation) });
}

function resolveSingleLineInputHeight(inputElement: HTMLTextAreaElement): number {
    const view = inputElement.ownerDocument.defaultView;
    if (!view) {
        return Math.max(inputElement.offsetHeight, 1);
    }
    const computed = view.getComputedStyle(inputElement);
    const lineHeight = Number.parseFloat(computed.lineHeight);
    const paddingTop = Number.parseFloat(computed.paddingTop);
    const paddingBottom = Number.parseFloat(computed.paddingBottom);
    const borderTop = Number.parseFloat(computed.borderTopWidth);
    const borderBottom = Number.parseFloat(computed.borderBottomWidth);
    const hasValidMetrics = Number.isFinite(lineHeight) && Number.isFinite(paddingTop) && Number.isFinite(paddingBottom) && Number.isFinite(borderTop) && Number.isFinite(borderBottom);
    if (!hasValidMetrics) {
        return Math.max(inputElement.offsetHeight, 1);
    }
    return Math.max(Math.ceil(lineHeight + paddingTop + paddingBottom + borderTop + borderBottom), 1);
}

export function updateInputState(context: ChatUIManagerContext): void {
    const input = getComposerInput(context);
    if (!input) {
        return;
    }

    const inputElement = input instanceof HTMLTextAreaElement ? input : null;
    const controlState = resolveComposerControlState(context);
    const hasText = controlState.hasText;
    const inputWrapper = inputElement?.closest('.chat-input-wrapper');
    if (inputWrapper instanceof HTMLElement && inputElement instanceof HTMLTextAreaElement) {
        context.dependencies.toggleClassName(inputWrapper, 'chat-input-wrapper--has-text', hasText);
        if (inputElement.isConnected) {
            const singleLineHeightPx = resolveSingleLineInputHeight(inputElement);
            context.dependencies.dom.setStyle(inputWrapper, '--chat-input-empty-height', `${singleLineHeightPx}px`);

            const inputHeightPx = Math.max(inputElement.offsetHeight, singleLineHeightPx);
            const isSingleLine = inputHeightPx <= singleLineHeightPx + 2;
            const actionsHeightPx = isSingleLine ? inputHeightPx : singleLineHeightPx;
            context.dependencies.dom.setStyle(inputWrapper, '--chat-input-actions-height', `${actionsHeightPx}px`);
        }
    }

    const actionBtn = getElement(context, 'actionBtn');
    if (!actionBtn) {
        return;
    }

    renderExecutionControls(context, controlState);
}

export { updateAttachmentsPreview };
