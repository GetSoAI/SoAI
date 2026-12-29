/* SoAI - Event-driven attachment upload handler shared by picker/camera inputs [frontend/assets/ts/pages/chat/controllers/chatmessagesendingcontroller/attachmentUploadEventController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isAbortError } from '@core/errors/abort.ts';
import { type ChatAttachmentIntake } from '@features/chat/public.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { refreshComposerState } from '@pages/chat/controllers/chatmessagesendingcontroller/effects.ts';
import type { MessageSendingHost } from '@pages/chat/controllers/chatmessagesendingcontroller/types.ts';

type AttachmentUploadSource = 'picker' | 'camera' | 'folder';

const handleAttachmentUploadFiles = async (host: MessageSendingHost, files: File[], source: AttachmentUploadSource, intake: ChatAttachmentIntake): Promise<void> => {
    const errorTitle = i18n.t('chat.upload.errorTitle');
    if (files.length === 0) {
        return;
    }
    try {
        await host.services.getAttachmentManager().handleUpload(files, {
            intake,
            source,
            visionSupported: host.model.isVisionSupportedForCurrentModel()
        });
    } catch (error) {
        if (isAbortError(error) || !intake.scope.isCurrent()) return;
        const runtimeError = ensureError(error);
        host.platform.handleError(runtimeError, errorTitle, { notify: true });
    }

    refreshComposerState(host, { updateInputState: false });
};

export { handleAttachmentUploadFiles };
