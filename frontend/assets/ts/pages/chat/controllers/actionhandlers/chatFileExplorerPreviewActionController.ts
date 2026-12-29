/* SoAI - Chat file card preview admission [frontend/assets/ts/pages/chat/controllers/actionhandlers/chatFileExplorerPreviewActionController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isFileExplorerContentPreviewApi, openFileExplorerContentPreview } from '@core/fileexplorerbrowser/contentPreview.ts';
import { decodeVirtualPathAttribute } from '@core/fileexplorerbrowser/paths.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { reportInlinePreviewRequestFailure } from '@features/chat/public.ts';
import type { ChatExecutionActionPort, ChatSharedActionPort } from '@pages/chat/controllers/actionhandlers/core/contracts.ts';

const openChatFileExplorerPreview = (host: { shared: ChatSharedActionPort; execution: ChatExecutionActionPort }, element: HTMLElement, isOriginCurrent: () => boolean): void => {
    const encodedPath = element.dataset['filePath'] ?? '';
    const path = decodeVirtualPathAttribute(encodedPath);
    if (!path) throw new Error('Chat file preview requires a virtual path');
    const api = host.shared.api;
    if (!isFileExplorerContentPreviewApi(api)) throw new Error('Chat file preview requires File Explorer access');
    const isCurrent = (): boolean => element.isConnected && isOriginCurrent() && element.dataset['filePath'] === encodedPath;
    if (!isCurrent()) return;
    terminateHandledPromise(
        host.execution.boundary('chat:openFileExplorerPreview', async () => {
            try {
                await openFileExplorerContentPreview(api, path, host.shared.owner, isCurrent);
            } catch (error) {
                if (isAbortError(error) || !isCurrent()) return;
                const failure = ensureError(error);
                reportInlinePreviewRequestFailure(failure, (message, type) => host.shared.feedback.show(message, type));
                throw failure;
            }
        })
    );
};

export { openChatFileExplorerPreview };
