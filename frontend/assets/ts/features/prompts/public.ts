/* SoAI - Prompts feature public surface [frontend/assets/ts/features/prompts/public.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export { PROMPTS_ENHANCER_MODAL_ID } from '@features/prompts/modals/constants.ts';
export { ColorToolkit, PROMPTS_ACTION_COLOR_SELECT } from '@features/prompts/colorToolkit.ts';
export { openPromptContentPreview } from '@features/prompts/promptPreview.ts';
export { buildPromptDownloadText, isPromptRecord, normalizePromptRecord } from '@features/prompts/promptRecords.ts';
export type { OpenPromptPreviewOptions, PromptPreviewHost } from '@features/prompts/promptPreview.ts';
export type { PromptRecord } from '@features/prompts/promptRecords.ts';
export { PromptsPickerModalController } from '@features/prompts/picker/PromptsPickerModalController.ts';
export type { PromptsPickerStreamManager } from '@features/prompts/picker/types.ts';
