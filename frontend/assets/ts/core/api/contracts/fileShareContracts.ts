/* SoAI - Original file sharing request contracts [frontend/assets/ts/core/api/contracts/fileShareContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonObject } from '@core/types/jsonValues.ts';

type FileShareRequest = Readonly<{ type: 'attachment'; conversationId: string; attachmentId: string }> | Readonly<{ type: 'workspace'; path: string }> | Readonly<{ type: 'tool'; path: string }> | Readonly<{ type: 'studio'; taskId: string; outputIndex: number }>;

const serializeFileShareRequest = (request: FileShareRequest): JsonObject => {
    if (request.type === 'attachment') return { type: request.type, 'conversation_id': request.conversationId, 'attachment_id': request.attachmentId };
    if (request.type === 'studio') return { type: request.type, 'task_id': request.taskId, 'output_index': request.outputIndex };
    return { type: request.type, path: request.path };
};

export { serializeFileShareRequest };
export type { FileShareRequest };
