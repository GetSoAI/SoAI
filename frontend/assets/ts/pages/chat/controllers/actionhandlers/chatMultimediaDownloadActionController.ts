/* SoAI - Chat multimedia download action [frontend/assets/ts/pages/chat/controllers/actionhandlers/chatMultimediaDownloadActionController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { downloadFileUrl } from '@core/api/fileUrlDownload.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { showOperationFailureNotification } from '@core/ui/notifications/operationFailure.ts';
import { readChatMultimediaPreviewDataset, requireChatMultimediaPreviewUrl } from '@features/chat/public.ts';
import type { ChatActionHandler, ChatExecutionActionPort, ChatSharedActionPort } from '@pages/chat/controllers/actionhandlers/core/contracts.ts';

interface ChatMultimediaDownloadHost {
    shared: Pick<ChatSharedActionPort, 'signal' | 'feedback'>;
    execution: Pick<ChatExecutionActionPort, 'boundary'>;
}

interface ChatMultimediaDownloadTarget {
    url: string;
    filename: string | null;
    image: boolean;
}

const readDownloadTarget = (actionElement: HTMLAnchorElement): ChatMultimediaDownloadTarget => {
    if (!actionElement.hasAttribute('data-media-type')) return { url: actionElement.href, filename: null, image: false };
    const media = readChatMultimediaPreviewDataset(actionElement);
    return { url: media.downloadUrl ?? requireChatMultimediaPreviewUrl(media, 'download'), filename: media.downloadName, image: media.type === 'image' };
};

const createChatMultimediaDownloadHandler = (host: ChatMultimediaDownloadHost): ChatActionHandler => {
    const pendingDownloads = new Set<string>();

    const download = async (target: ChatMultimediaDownloadTarget): Promise<void> => {
        const signal = host.shared.signal();
        pendingDownloads.add(target.url);
        try {
            await host.execution.boundary('chat:downloadMultimedia', () => downloadFileUrl(target.url, { filename: target.filename, signal }));
            if (!signal?.aborted) host.shared.feedback.show(i18n.t('common.notifications.downloadStarted'), 'download');
        } catch (error) {
            if (isAbortError(error) || signal?.aborted) return;
            showOperationFailureNotification({
                error: ensureError(error),
                notificationMessage: target.image ? i18n.t('studio.tile.downloadFailed') : i18n.t('common.errors.operationFailed'),
                showNotification: (message, type) => host.shared.feedback.show(message, type, 6000)
            });
        } finally {
            pendingDownloads.delete(target.url);
        }
    };

    return (actionElement, event): void => {
        if (!(actionElement instanceof HTMLAnchorElement)) throw new TypeError('Chat multimedia download action must be an anchor');
        event.preventDefault();
        const target = readDownloadTarget(actionElement);
        if (!pendingDownloads.has(target.url)) terminateHandledPromise(download(target));
    };
};

export { createChatMultimediaDownloadHandler };
