/* SoAI - Tool names without their external MCP server identifier [frontend/assets/ts/core/mcp/qualifiedToolName.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const QUALIFIED_TOOL_NAME_SEPARATOR = '__';

const resolveUnqualifiedToolName = (toolName: string): string => {
    const separatorIndex = toolName.indexOf(QUALIFIED_TOOL_NAME_SEPARATOR);
    if (separatorIndex < 1) return toolName;
    return toolName.slice(separatorIndex + QUALIFIED_TOOL_NAME_SEPARATOR.length) || toolName;
};

export { resolveUnqualifiedToolName };
