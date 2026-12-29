/* SoAI - Knowledge processing notification operation identities [frontend/assets/ts/core/notifications/knowledgeProcessingIdentity.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { sha256Hex } from '@core/security/sha256.ts';

const knowledgeProcessingNotificationIdentity = (attachmentId: string, taskId: string | null): string => {
    const parts = [attachmentId, taskId || attachmentId].map((part) => part.trim());
    return `knowledge.processing:${sha256Hex(parts.join('\u001f')).slice(0, 32)}`;
};

export { knowledgeProcessingNotificationIdentity };
