/* SoAI - Shared file validation helpers for chat attachments [frontend/assets/ts/features/chat/attachments/attachmentValidation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isString } from '@core/typeGuards.ts';
import { getFileExtension } from '@features/chat/ChatAttachmentSupport.ts';

const normalizeChatUploadFileName = (file: File): string | null => {
    const fileName = file.name;
    if (!isString(fileName)) {
        return null;
    }
    const trimmed = fileName.trim();
    return trimmed ? trimmed : null;
};

const resolveChatUploadUnsupportedTypeLabel = (file: File): string | null => {
    const rawType = file.type;
    if (isString(rawType)) {
        const trimmedType = rawType.trim();
        if (trimmedType) {
            return trimmedType;
        }
    }
    const extension = getFileExtension(file.name);
    if (extension) {
        return `.${extension}`;
    }
    return null;
};

export { normalizeChatUploadFileName, resolveChatUploadUnsupportedTypeLabel };
