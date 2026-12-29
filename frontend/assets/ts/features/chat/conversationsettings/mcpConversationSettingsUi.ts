/* SoAI - Chat feature MCP conversation settings UI [frontend/assets/ts/features/chat/conversationsettings/mcpConversationSettingsUi.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { isToolAvailable, type BuildToggleSwitch, type McpToolGroupRenderHost } from '@core/mcp/toolGroupRendering.ts';
import { renderMcpToolModeGroups, resolveMcpToolModeLabel, resolveModeToolSelection } from '@core/mcp/toolModeRendering.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { MCP_CONVERSATION_ACTION_TOOL_MODE_SELECT, MCP_CONVERSATION_ACTION_TOOL_SEARCH } from '@features/chat/conversationsettings/mcpconversationsettingscontroller/actionIds.ts';
import { isKnowledgeToolSelectionLocked, resolveKnowledgeDefaultToolsHintText, resolveKnowledgeToolLockReason } from '@features/chat/conversationsettings/mcpKnowledgeState.ts';
import type { McpConfig, McpTool, McpToolMode } from '@features/chat/conversationsettings/settingsModels.ts';

interface McpConversationSettingsUiRenderHost extends McpToolGroupRenderHost {
    updateHTML(element: Element, html: string): void;
    toggleClassName(element: Element, className: string, add: boolean): void;
    dom: { getDocument(): Document };
}

const countAvailableModeTools = (config: McpConfig, tools: McpTool[], mode: McpToolMode): number => {
    const selection = resolveModeToolSelection(config, mode);
    return tools.filter((tool) => selection.has(tool.name) && isToolAvailable(tool, config.serverConfigs)).length;
};

const renderConversationMcpToolModeGroups = (inputArguments: { host: McpConversationSettingsUiRenderHost; container: Element; emptyState: Element; config: McpConfig; tools: McpTool[]; activeToolTab: McpToolMode; toolModes?: readonly McpToolMode[] | undefined; toolModeAction: string; buildToggleSwitch: BuildToggleSwitch; toggleClassName?: string | undefined; toggleIdPrefix?: string | undefined; collapsedToolGroups?: boolean | undefined; toolGroupToggleAction?: string | undefined; toolGroupToggleIcon?: TrustedHtml | undefined; expandedToolGroupIds?: ReadonlySet<string> | undefined; showServerToggles?: boolean | undefined; toolSearchAction?: string | undefined }): void => {
    renderMcpToolModeGroups({
        host: inputArguments.host,
        container: inputArguments.container,
        emptyState: inputArguments.emptyState,
        config: inputArguments.config,
        tools: inputArguments.tools,
        activeToolTab: inputArguments.activeToolTab,
        toolModes: inputArguments.toolModes,
        toolModeAction: inputArguments.toolModeAction,
        buildToggleSwitch: inputArguments.buildToggleSwitch,
        applyServerToolAvailability: () => {},
        toggleClassName: inputArguments.toggleClassName,
        toggleIdPrefix: inputArguments.toggleIdPrefix,
        collapsedToolGroups: inputArguments.collapsedToolGroups,
        toolGroupToggleAction: inputArguments.toolGroupToggleAction,
        toolGroupToggleIcon: inputArguments.toolGroupToggleIcon,
        expandedToolGroupIds: inputArguments.expandedToolGroupIds,
        showServerToggles: inputArguments.showServerToggles,
        toolSearchAction: inputArguments.toolSearchAction,
        isSelectionLocked: isKnowledgeToolSelectionLocked,
        resolveLockReason: resolveKnowledgeToolLockReason
    });
};

export const renderMcpDefaultToolsSummary = (inputArguments: { host: McpConversationSettingsUiRenderHost; summary: Element; config: McpConfig | null; tools: McpTool[]; activeToolTab: McpToolMode; toolModes?: readonly McpToolMode[] | undefined }): void => {
    const config = inputArguments.config;
    if (config === null) {
        inputArguments.host.updateText(inputArguments.summary, i18n.t('chat.configuration.mcp.defaultTools.summary', { count: 0 }));
        return;
    }
    const count = countAvailableModeTools(config, inputArguments.tools, inputArguments.activeToolTab);
    inputArguments.host.updateText(inputArguments.summary, i18n.t('chat.configuration.mcp.defaultTools.summary', { count }));
};

export const renderMcpTools = (inputArguments: { host: McpConversationSettingsUiRenderHost; container: Element; emptyState: Element; config: McpConfig; tools: McpTool[]; activeToolTab: McpToolMode; toolModes?: readonly McpToolMode[] | undefined; buildToggleSwitch: BuildToggleSwitch; applyServerToolAvailability(serverConfigs: Record<string, boolean>): void; collapsedToolGroups?: boolean | undefined; toolGroupToggleAction?: string | undefined; toolGroupToggleIcon?: TrustedHtml | undefined; expandedToolGroupIds?: ReadonlySet<string> | undefined; showServerToggles?: boolean | undefined }): void => {
    renderConversationMcpToolModeGroups({
        host: inputArguments.host,
        container: inputArguments.container,
        emptyState: inputArguments.emptyState,
        config: inputArguments.config,
        tools: inputArguments.tools,
        activeToolTab: inputArguments.activeToolTab,
        toolModes: inputArguments.toolModes,
        toolModeAction: MCP_CONVERSATION_ACTION_TOOL_MODE_SELECT,
        buildToggleSwitch: inputArguments.buildToggleSwitch,
        collapsedToolGroups: inputArguments.collapsedToolGroups,
        toolGroupToggleAction: inputArguments.toolGroupToggleAction,
        toolGroupToggleIcon: inputArguments.toolGroupToggleIcon,
        expandedToolGroupIds: inputArguments.expandedToolGroupIds,
        showServerToggles: inputArguments.showServerToggles,
        toolSearchAction: MCP_CONVERSATION_ACTION_TOOL_SEARCH
    });
    inputArguments.applyServerToolAvailability(inputArguments.config.serverConfigs);
};

export const renderMcpDefaultToolsModal = (inputArguments: { host: McpConversationSettingsUiRenderHost; container: Element; emptyState: Element; config: McpConfig; tools: McpTool[]; activeToolTab: McpToolMode; toolModes?: readonly McpToolMode[] | undefined; buildToggleSwitch: BuildToggleSwitch; collapsedToolGroups?: boolean | undefined; toolGroupToggleAction?: string | undefined; toolGroupToggleIcon?: TrustedHtml | undefined; expandedToolGroupIds?: ReadonlySet<string> | undefined }): void => {
    renderConversationMcpToolModeGroups({
        host: inputArguments.host,
        container: inputArguments.container,
        emptyState: inputArguments.emptyState,
        config: inputArguments.config,
        tools: inputArguments.tools,
        activeToolTab: inputArguments.activeToolTab,
        toolModes: inputArguments.toolModes,
        toolModeAction: MCP_CONVERSATION_ACTION_TOOL_MODE_SELECT,
        buildToggleSwitch: inputArguments.buildToggleSwitch,
        toggleClassName: 'mcp-default-tool-toggle mcp-input',
        toggleIdPrefix: 'mcp-default-tool-toggle',
        collapsedToolGroups: inputArguments.collapsedToolGroups,
        toolGroupToggleAction: inputArguments.toolGroupToggleAction,
        toolGroupToggleIcon: inputArguments.toolGroupToggleIcon,
        expandedToolGroupIds: inputArguments.expandedToolGroupIds,
        toolSearchAction: MCP_CONVERSATION_ACTION_TOOL_SEARCH
    });
};

export const renderMcpKnowledgeManagedDefaultToolsHint = (inputArguments: { host: McpConversationSettingsUiRenderHost; element: Element; config: McpConfig | null }): void => {
    inputArguments.host.updateText(inputArguments.element, resolveKnowledgeDefaultToolsHintText(inputArguments.config));
};

export { resolveMcpToolModeLabel };
