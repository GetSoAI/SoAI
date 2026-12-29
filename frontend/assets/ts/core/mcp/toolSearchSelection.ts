/* SoAI - Automatic MCP discovery selection [frontend/assets/ts/core/mcp/toolSearchSelection.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import type { McpToolMode } from '@core/mcp/configTypes.ts';
import { isMcpToolServerEnabled } from '@core/mcp/serverSettings.ts';
import { isMcpToolMode } from '@core/mcp/toolModeSelection.ts';
import { getBusyDisabledToken } from '@core/ui/controls/busyDisabledState.ts';
import { updateToggleLabel } from '@core/toggleSwitch.ts';

const TOOL_SCHEMA_SEARCH_NAME = 'tool_search';
const DIRECT_TOOL_SCHEMA_LIMIT = 20;

const syncMcpToolSearchSelection = (root: Element, serverConfigs: Record<string, boolean>, readOnly = false): Set<McpToolMode> => {
    const inputs: HTMLInputElement[] = [];
    for (const element of dom.resolveAll('.mcp-tool-toggle, .mcp-default-tool-toggle', root)) {
        if (!(element instanceof HTMLInputElement)) throw new Error('MCP tool toggle must be an input');
        inputs.push(element);
    }
    const selected: Record<McpToolMode, Set<string>> = { default: new Set(), plan: new Set(), execute: new Set() };
    for (const input of inputs) {
        const mode = input.dataset['toolMode'] ?? null;
        const name = input.dataset['toolName'];
        if (isMcpToolMode(mode) && name && name !== TOOL_SCHEMA_SEARCH_NAME && input.checked && input.dataset['toolAllowed'] !== 'false' && isMcpToolServerEnabled(input.dataset['serverId'] ?? '', serverConfigs)) selected[mode].add(name);
    }
    const requiredModes = new Set<McpToolMode>();
    for (const input of inputs) {
        const mode = input.dataset['toolMode'] ?? null;
        if (input.dataset['toolName'] !== TOOL_SCHEMA_SEARCH_NAME || !isMcpToolMode(mode)) continue;
        const available = input.dataset['toolAllowed'] !== 'false' && isMcpToolServerEnabled(input.dataset['serverId'] ?? '', serverConfigs);
        const required = available && selected[mode].size > DIRECT_TOOL_SCHEMA_LIMIT;
        input.dataset['selectionLocked'] = required ? 'true' : 'false';
        input.disabled = readOnly || getBusyDisabledToken(input) !== null || required || !available;
        if (required) {
            input.checked = true;
            requiredModes.add(mode);
        }
        updateToggleLabel(input, { checked: input.checked });
    }
    return requiredModes;
};

export { syncMcpToolSearchSelection, TOOL_SCHEMA_SEARCH_NAME };
