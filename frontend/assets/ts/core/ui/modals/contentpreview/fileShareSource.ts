/* SoAI - File sharing source identity attributes [frontend/assets/ts/core/ui/modals/contentpreview/fileShareSource.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { FileSharePreparer } from '@core/api/endpoints/fileShares.ts';
import { copySoaiPathTokenToClipboard } from '@core/fileexplorerbrowser/soaiPathClipboard.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { requireSoaiPathTokenPath } from '@core/soailinks/codec.ts';
import { uiAttributes } from '@core/security/uiHtml.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import type { ContentPreviewShareSource, ContentPreviewOpenRequest } from '@core/ui/modals/contentpreview/types.ts';
import { parseNonNegativeIntegerFromString } from '@core/dom/attributes.ts';

const fileShareAttributes = (source: ContentPreviewShareSource | null | undefined): Record<string, string | number> => {
    if (source?.type === 'attachment') return { 'data-file-share-type': source.type, 'data-file-share-conversation-id': source.conversationId, 'data-file-share-attachment-id': source.attachmentId };
    if (source?.type === 'workspace' || source?.type === 'tool') return { 'data-file-share-type': source.type, 'data-file-share-path': source.path };
    if (source?.type === 'studio') return { 'data-file-share-type': source.type, 'data-file-share-task-id': source.taskId, 'data-file-share-output-index': source.outputIndex };
    if (source?.type === 'inline' || source?.type === 'download') return { 'data-file-share-type': source.type, 'data-file-share-url': source.url, 'data-file-share-filename': source.filename };
    return {};
};

const renderFileShareSource = (source: ContentPreviewShareSource | null | undefined): TrustedHtml => uiAttributes(fileShareAttributes(source));

const applyFileShareSource = (element: HTMLElement, source: ContentPreviewShareSource | null | undefined): void => {
    for (const name of element.getAttributeNames()) {
        if (name.startsWith('data-file-share-')) element.removeAttribute(name);
    }
    for (const [name, value] of Object.entries(fileShareAttributes(source))) element.setAttribute(name, String(value));
};

const readFileShareSource = (element: HTMLElement): ContentPreviewShareSource | null => {
    const type = element.dataset['fileShareType'];
    if (type === undefined) return null;
    if (type === 'attachment') {
        const conversationId = element.dataset['fileShareConversationId'];
        const attachmentId = element.dataset['fileShareAttachmentId'];
        if (conversationId && attachmentId) return { type, conversationId, attachmentId };
    } else if (type === 'workspace' || type === 'tool') {
        const path = element.dataset['fileSharePath'];
        if (path) return { type, path };
    } else if (type === 'studio') {
        const taskId = element.dataset['fileShareTaskId'];
        const output = element.dataset['fileShareOutputIndex'];
        if (taskId && output) return { type, taskId, outputIndex: parseNonNegativeIntegerFromString(output, 'Saved file output index') };
    } else if (type === 'inline' || type === 'download') {
        const url = element.dataset['fileShareUrl'];
        const filename = element.dataset['fileShareFilename'];
        if (url && filename) return { type, url, filename };
    }
    throw new Error('File sharing source identity is invalid');
};

export { renderFileShareSource, readFileShareSource, applyFileShareSource };

const withFileShareAction = (request: ContentPreviewOpenRequest, prepareShare: FileSharePreparer): ContentPreviewOpenRequest => {
    const source = request.shareSource;
    if (!source) return request;
    return Object.freeze({
        ...request,
        ...(request.type === 'image' && request.resolveWorkspacePath == null ? { resolveWorkspacePath: async (signal: AbortSignal): Promise<string> => (source.type === 'workspace' ? source.path : requireSoaiPathTokenPath(await prepareShare(source, signal))) } : {}),
        onRequestAttach: async (signal?: AbortSignal): Promise<void> => {
            const token = await prepareShare(source, signal);
            throwIfAborted(signal);
            await copySoaiPathTokenToClipboard(token);
        }
    });
};
export { withFileShareAction };
