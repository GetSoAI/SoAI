/* SoAI - Chat feature MCP tools toggle button state [frontend/assets/ts/features/chat/conversationsettings/mcpToolsToggleButtonState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { applyAuthorityLockedButtonState, type ConversationAuthorityLock } from '@core/chat/conversationAuthorityLock.ts';
import { getBusyDisabledToken } from '@core/ui/controls/busyDisabledState.ts';

const MCP_TOOLS_SETTINGS_AVAILABLE_ATTRIBUTE = 'data-tools-settings-available';

interface McpToolsToggleButtonState {
    toolsEnabled: boolean;
    modeRequiresTools: boolean;
    conversationExecuting: boolean;
    authorityLock: ConversationAuthorityLock | null;
}

const resolveUnlockedHint = (state: McpToolsToggleButtonState, toggleToolsLabel: string): string => {
    if (state.modeRequiresTools) {
        return i18n.t('chat.holdShortcuts.toolsRestrictedHint', { reason: i18n.t('chat.agent.tools.requiredForMode') });
    }
    if (state.conversationExecuting) {
        return i18n.t('chat.holdShortcuts.toolsRestrictedHint', { reason: i18n.t('chat.agent.tools.lockedWhileConversationRunning') });
    }
    return i18n.t('chat.holdShortcuts.toolsToggleHint', { action: toggleToolsLabel });
};

const applyMcpToolsToggleButtonState = (button: Element, state: McpToolsToggleButtonState): void => {
    if (!(button instanceof HTMLButtonElement)) {
        throw new TypeError('Chat tools toggle control must be a button');
    }
    const active = state.toolsEnabled || state.modeRequiresTools;
    const toggleRestricted = state.modeRequiresTools || state.conversationExecuting;
    const toggleToolsLabel = i18n.t('chat.header.toggleTools');
    button.classList.toggle('u-hidden', state.modeRequiresTools);
    button.classList.toggle('is-tools-active', active);
    syncAttributeValue(button, 'data-tools-mode-locked', state.modeRequiresTools ? 'true' : 'false');
    syncAttributeValue(button, 'data-tools-execution-locked', state.conversationExecuting ? 'true' : 'false');
    syncAttributeValue(button, 'aria-pressed', active ? 'true' : 'false');
    if (getBusyDisabledToken(button) !== null) {
        syncAttributeValue(button, MCP_TOOLS_SETTINGS_AVAILABLE_ATTRIBUTE, 'false');
        return;
    }
    const settingsAvailable = state.authorityLock === null;
    syncAttributeValue(button, MCP_TOOLS_SETTINGS_AVAILABLE_ATTRIBUTE, settingsAvailable ? 'true' : 'false');
    const unlockedHint = resolveUnlockedHint(state, toggleToolsLabel);
    applyAuthorityLockedButtonState(button, {
        lock: state.authorityLock,
        actionLabel: toggleToolsLabel,
        unlockedAriaLabel: unlockedHint,
        unlockedTooltip: unlockedHint,
        unlockedDisabled: false,
        unlockedToggleDisabled: toggleRestricted
    });
};

const isMcpToolsSettingsNavigationAllowed = (button: HTMLElement): boolean => button instanceof HTMLButtonElement && button.getAttribute(MCP_TOOLS_SETTINGS_AVAILABLE_ATTRIBUTE) === 'true' && getBusyDisabledToken(button) === null;

export { applyMcpToolsToggleButtonState, isMcpToolsSettingsNavigationAllowed, MCP_TOOLS_SETTINGS_AVAILABLE_ATTRIBUTE };
