/* SoAI - Chat tool live result hydration policy [frontend/assets/ts/features/chat/toolactivity/toolLiveResultPolicy.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isJsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { normalizeToolLeafName } from '@features/chat/toolactivity/toolLeafName.ts';

const SHELL_OUTPUT_WINDOW_TOOL_LEAF_NAMES = new Set(['shell', 'shell_write_stdin', 'shell_wait']);

const DETAIL_HYDRATED_RUNNING_RESULT_TOOL_LEAF_NAMES = new Set([...SHELL_OUTPUT_WINDOW_TOOL_LEAF_NAMES, 'subagent_spawn', 'read_video', 'hardware_benchmark']);

const toolRunningResultIsDetailHydrated = (toolName: string): boolean => {
    return DETAIL_HYDRATED_RUNNING_RESULT_TOOL_LEAF_NAMES.has(normalizeToolLeafName(toolName));
};

const toolUsesShellOutputWindow = (toolName: string): boolean => SHELL_OUTPUT_WINDOW_TOOL_LEAF_NAMES.has(normalizeToolLeafName(toolName));

const toolResultUsesShellOutputWindow = (toolName: string, result: JsonValue | undefined): boolean => toolUsesShellOutputWindow(toolName) && isJsonObject(result) && isJsonObject(result['output_window']);

export { toolRunningResultIsDetailHydrated, toolUsesShellOutputWindow, toolResultUsesShellOutputWindow };
