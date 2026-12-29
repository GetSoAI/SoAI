/* SoAI - Shared attachment upload pipeline for chat file/camera inputs [frontend/assets/ts/features/chat/attachments/attachmentUploadPipeline.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { fetchSystemLimits, getCameraVisionUploadEnabled, getMaxFileUploadBytes } from '@core/api/systemLimitsService.ts';
import { errorHandler } from '@core/errorHandler.ts';
import type { AttachmentAcquisitionScope } from '@core/attachments/protocols.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { createUploadSizeError } from '@core/errors/uploadSizeError.ts';
import { notifyHandledOperationError } from '@core/operationErrorNotifier.ts';
import { showNotification } from '@core/ui/notifications/notifications.ts';
import { i18n } from '@core/i18n/index.ts';
import type { ModuleLogger } from '@core/moduleContext.ts';
import { isSupportedChatImageFile } from '@features/chat/ChatAttachmentSupport.ts';
import type { ChatAttachmentFailureReporter } from '@features/chat/attachments/attachmentPhysicalLifecycle.ts';
import { normalizeChatUploadFileName } from '@features/chat/attachments/attachmentValidation.ts';
import { normalizeImageMimeTypeFromHeader } from '@features/chat/imageMimeSniffer.ts';
import { createChatUploadAttachment } from '@features/chat/attachments/attachmentCreation.ts';
import type { ChatAttachment } from '@features/chat/ChatTypes.ts';

type AttachmentUploadSource = 'picker' | 'camera' | 'folder';

type PrepareChatAttachmentUploadArguments = {
    scope: AttachmentAcquisitionScope;
    files: File[];
    source: AttachmentUploadSource;
    visionSupported: boolean;

    logger: ModuleLogger;
    errorHandler: ChatAttachmentFailureReporter;
};

const notifyLimitsUnavailable = (inputArguments: PrepareChatAttachmentUploadArguments): void => {
    const message = inputArguments.source === 'camera' ? i18n.t('chat.upload.cameraLimitsUnavailable') : i18n.t('chat.upload.limitsUnavailable');
    showNotification(message, 'error');
};

const prepareChatAttachmentUploads = async (inputArguments: PrepareChatAttachmentUploadArguments): Promise<ChatAttachment[]> => {
    if (inputArguments.files.length === 0) return [];
    try {
        await fetchSystemLimits({ fresh: true });
    } catch (error) {
        if (!inputArguments.scope.isCurrent() || isAbortError(error)) return [];
        const runtimeError = ensureError(error);
        errorHandler.warn('ChatAttachmentUploadPipeline', 'Failed to fetch system limits for attachment upload', runtimeError);
        notifyLimitsUnavailable(inputArguments);
        return [];
    }
    if (!inputArguments.scope.isCurrent()) return [];
    const camera = inputArguments.source === 'camera';
    const draftSource = camera ? 'camera' : 'upload';
    const prepareCameraVision = camera && inputArguments.visionSupported && getCameraVisionUploadEnabled();
    const maximumBytes = getMaxFileUploadBytes();
    const title = i18n.t('chat.upload.errorTitle');
    const attachments: ChatAttachment[] = [];
    const rejectedFileNames: string[] = [];
    for (const file of inputArguments.files) {
        if (!inputArguments.scope.isCurrent()) return [];
        const displayName = normalizeChatUploadFileName(file);
        if (displayName === null) {
            inputArguments.errorHandler(new Error('Chat upload file name is invalid'), title, i18n.t('chat.upload.invalidFileName'));
            continue;
        }
        if (file.size > maximumBytes) {
            rejectedFileNames.push(displayName);
            continue;
        }
        if (!prepareCameraVision) {
            attachments.push(createChatUploadAttachment(file, displayName, !camera && inputArguments.visionSupported && isSupportedChatImageFile(file), draftSource));
            continue;
        }
        let normalized: File | null;
        try {
            normalized = await normalizeImageMimeTypeFromHeader(file);
        } catch (error) {
            if (!inputArguments.scope.isCurrent() || isAbortError(error)) return [];
            inputArguments.logger('warn', 'Chat image MIME normalization failed', ensureError(error));
            normalized = null;
        }
        if (!inputArguments.scope.isCurrent()) return [];
        if (normalized === null) {
            inputArguments.errorHandler(new Error('Chat camera image format is not supported'), title, i18n.t('chat.upload.cameraUnsupportedImage', { name: displayName }));
            continue;
        }
        attachments.push(createChatUploadAttachment(normalized, displayName, true, draftSource));
    }
    if (rejectedFileNames.length > 0) notifyHandledOperationError(createUploadSizeError(maximumBytes, rejectedFileNames));
    return attachments;
};

export { prepareChatAttachmentUploads };
export type { AttachmentUploadSource };
