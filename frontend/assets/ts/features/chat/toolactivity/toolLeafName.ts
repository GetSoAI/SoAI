/* SoAI - Canonical tool name normalization for chat tool activity [frontend/assets/ts/features/chat/toolactivity/toolLeafName.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const normalizeToolLeafName = (toolName: string): string => {
    return toolName.split('.').slice(-1)[0]?.trim().toLowerCase().replace(/\s+/g, '_') ?? '';
};

const isImageOperationToolName = (toolName: string): boolean => ['generate_image', 'edit_image', 'upscale_image'].includes(normalizeToolLeafName(toolName));

export { isImageOperationToolName, normalizeToolLeafName };
