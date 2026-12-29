/* SoAI - Chat feature attachment support [frontend/assets/ts/features/chat/ChatAttachmentSupport.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isString } from '@core/typeGuards.ts';
import { isImageMimeType } from '@core/media/mimeTypes.ts';
import { hasCanonicalSoaiFileMetadata } from '@features/chat/attachments/soaiFileContentPart.ts';
import { isSoaiPathDraftRecord } from '@features/chat/attachments/soaiPathDraftRecords.ts';
import type { ChatAttachment } from '@features/chat/ChatTypes.ts';

const CHAT_IMAGE_FILE_EXTENSIONS: ReadonlySet<string> = new Set(['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'heic', 'heif']);

const getFileExtension = (name: string | null | undefined): string | null => {
    if (!isString(name)) return null;
    const index = name.lastIndexOf('.');
    if (index < 0 || index === name.length - 1) {
        return null;
    }
    return name.slice(index + 1).toLowerCase();
};

const isSupportedChatImageFile = (file: { type?: string | null; name?: string | null } | null | undefined): boolean => {
    if (!file) {
        return false;
    }
    const typeValue = file.type;
    const normalizedType = isString(typeValue) ? typeValue.trim().toLowerCase() : '';
    if (normalizedType && isImageMimeType(normalizedType)) {
        return true;
    }
    const nameValue = file.name;
    const extension = getFileExtension(nameValue);
    if (!extension) {
        return false;
    }
    return CHAT_IMAGE_FILE_EXTENSIONS.has(extension.trim());
};

const isChatAttachmentReadyForSend = (attachment: ChatAttachment | null | undefined): boolean => {
    if (!attachment) {
        return false;
    }
    if (isSoaiPathDraftRecord(attachment.soaiPathRecord)) {
        return attachment.parseStatus === 'ready';
    }
    if (!hasCanonicalSoaiFileMetadata(attachment)) {
        return false;
    }
    return attachment.parseStatus === 'ready';
};

export { getFileExtension, isChatAttachmentReadyForSend, isSupportedChatImageFile };
