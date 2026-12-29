/* SoAI - Chat attachment creation from prepared uploads [frontend/assets/ts/features/chat/attachments/attachmentCreation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { serverEpochMs } from '@core/time/clock.ts';
import { generateSecureId } from '@core/primitives/idGenerator.ts';
import type { ChatAttachment, ChatAttachmentDraftSource } from '@features/chat/ChatTypes.ts';

const createChatUploadAttachment = (file: File, displayName: string, isImage: boolean, draftSource: Extract<ChatAttachmentDraftSource, 'upload' | 'camera'>): ChatAttachment => ({
    id: `local_${generateSecureId()}`,
    file,
    name: displayName,
    size: file.size,
    type: file.type,
    isImage,
    parseStatus: 'processing',
    draftAddedAtMs: serverEpochMs(),
    draftSource
});

export { createChatUploadAttachment };
