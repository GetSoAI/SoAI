/* SoAI - Automation feature MCP DOM [frontend/assets/ts/features/automation/modals/mcpDom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolve } from '@core/dom/dom.ts';

const requireAutomationMcpToolsList = (modalRoot: Element): HTMLElement => {
    const element = resolve('.mcp-tools-list', modalRoot);
    if (element instanceof HTMLElement) {
        return element;
    }
    throw new Error('Automation MCP tools list is missing');
};

const requireAutomationMcpToolsEmpty = (modalRoot: Element): HTMLElement => {
    const element = resolve('.mcp-tools-empty', modalRoot);
    if (element instanceof HTMLElement) {
        return element;
    }
    throw new Error('Automation MCP tools empty state is missing');
};

export { requireAutomationMcpToolsEmpty, requireAutomationMcpToolsList };
