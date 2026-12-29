/* SoAI - File explorer content preview modal launcher [frontend/assets/ts/core/fileexplorerbrowser/contentPreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';
import { downloadFileExplorerPath } from '@core/fileexplorerbrowser/pathDownload.ts';
import type { BufferedApiResponse } from '@core/api/bufferedResponse.ts';
import type { FileExplorerMetadataResponse, FileExplorerMoveMutationResponse, FileExplorerPathMutationResponse, FileExplorerPreviewResponse } from '@core/api/contracts/fileExplorerContractTypes.ts';
import { buildFileExplorerPreviewUrl } from '@core/api/endpoints/fileExplorerPaths.ts';

import { ensureError } from '@core/errors/coerce.ts';
import { buildFileExplorerDeepLink, fileExplorerRevealTarget } from '@core/fileexplorerbrowser/deepLinks.ts';
import { createFileTextPreview, prepareFilePreview, readFileTextPreview } from '@core/fileexplorerbrowser/previewPreparation.ts';
import { type LifecycleRun } from '@core/lifecycle/lifecycleScope.ts';
import { parseFileBrowserMetadataPayload, parseFileBrowserReadPayload } from '@core/fileexplorerbrowser/payloads.ts';
import { basenameVirtualPath, toVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { copySoaiPathLinkToClipboard } from '@core/fileexplorerbrowser/soaiPathClipboard.ts';

import { i18n } from '@core/i18n/index.ts';
import { hasFunctionProperties, isObject } from '@core/typeGuards.ts';
import { createDocumentOrPdfContentPreviewRequest } from '@core/ui/modals/contentpreview/pdfPreview.ts';
import { createMediaContentPreviewRequest } from '@core/ui/modals/contentpreview/requestFactories.ts';
import { resolveFileExplorerPreviewHeaderDescriptionForFile } from '@core/ui/modals/contentpreview/headerDescriptions.ts';
import { requireContentPreviewModalService } from '@core/ui/modals/contentpreview/service.ts';
import type { ContentPreviewTextSaveResult } from '@core/ui/modals/contentpreview/types.ts';
import { showNotification } from '@core/ui/notifications/notifications.ts';
import { copyTextWithBrowserClipboardFeedback } from '@core/ui/notifications/clipboardCopy.ts';
import { type FileTextSaveDraft, resolveFileTextDestination, commitExistingFileTextSaveTransaction } from '@core/fileexplorerbrowser/fileTextSaveTransaction.ts';

interface FileExplorerContentPreviewApi {
    fileExplorer: {
        metadata(path: string, options?: { includeHash?: boolean; signal?: AbortSignal }): Promise<FileExplorerMetadataResponse>;
        readPreview(path: string, options?: { signal?: AbortSignal; encoding?: 'windows-1252' }): Promise<FileExplorerPreviewResponse>;
        download(path: string, options?: { signal?: AbortSignal }): Promise<BufferedApiResponse>;
        write(path: string, content: string, options: { expectedSha256: string }): Promise<FileExplorerPathMutationResponse>;
        move(source: string, destination: string, options: { expectedSha256: string }): Promise<FileExplorerMoveMutationResponse>;
    };
}

const previewScopes = new WeakMap<PresentationOwner, LifecycleRun>();

const cancelFileExplorerContentPreviewRequest = (owner: PresentationOwner): void => {
    previewScopes.get(owner)?.controller.abort('file-preview-cancelled');
};

const isFileExplorerContentPreviewApi = <T>(value: T): value is T & FileExplorerContentPreviewApi => {
    if (!isObject(value)) {
        return false;
    }
    if (!('fileExplorer' in value)) {
        return false;
    }
    const fileExplorer = value['fileExplorer'];
    if (!isObject(fileExplorer)) {
        return false;
    }
    return hasFunctionProperties(fileExplorer, ['metadata', 'readPreview', 'download', 'write', 'move']);
};

const copyFileExplorerPreviewText = async (text: string): Promise<void> => {
    await copyTextWithBrowserClipboardFeedback(
        {
            showNotification: (message, type): void => {
                showNotification(message, type);
            }
        },
        {
            text,
            successMessage: i18n.t('fileExplorer.modal.copySuccess'),
            errorMessage: i18n.t('fileExplorer.modal.copyFailed'),
            unavailableMessage: i18n.t('fileExplorer.modal.copyFailed'),
            unavailableType: 'error'
        }
    );
};

const saveFileExplorerPreviewText = async (api: FileExplorerContentPreviewApi, path: string, mimeType: string, draft: FileTextSaveDraft, expectedSha256: string | null, isCurrent: () => boolean): Promise<ContentPreviewTextSaveResult | null> => {
    if (!expectedSha256) throw new Error('Missing source fingerprint');
    const requestedPath = resolveFileTextDestination(path, draft.title);
    const outcome = await commitExistingFileTextSaveTransaction({
        sha256: draft.sha256,
        readSource: (source) => api.fileExplorer.readPreview(source),
        sourcePath: path,
        expectedSha256,
        destinationPath: requestedPath,
        content: draft.content,
        writeFile: (writePath, content, digest) => api.fileExplorer.write(writePath, content, { expectedSha256: digest }).then(() => undefined),
        movePath: (sourcePath, destinationPath, digest) => api.fileExplorer.move(sourcePath, destinationPath, { expectedSha256: digest }).then(() => undefined)
    });
    if (!isCurrent()) {
        return null;
    }
    if (outcome.renameError) {
        showNotification(i18n.t('fileExplorer.modal.saveRenameFailed'), 'warning');
    } else {
        showNotification(i18n.t('fileExplorer.modal.saveSuccess'), 'success');
    }
    const committedPath = outcome.committedPath;
    return {
        baseline: { title: basenameVirtualPath(committedPath), content: draft.content, promptColor: null },
        sourceReference: { type: 'path', value: committedPath },
        headerDescription: resolveFileExplorerPreviewHeaderDescriptionForFile(mimeType),
        openSourceUrl: buildFileExplorerDeepLink(fileExplorerRevealTarget(committedPath))
    };
};

const openFileExplorerContentPreview = async (api: FileExplorerContentPreviewApi, path: string, owner: PresentationOwner, isCallerCurrent: () => boolean = () => true): Promise<boolean> => {
    const service = requireContentPreviewModalService();
    const run = service.beginOpen(owner);
    if (!run) return true;
    previewScopes.set(owner, run);
    const isOwnerCurrent = (): boolean => !run.signal.aborted && previewScopes.get(owner) === run && (owner.type === 'global' || owner.admission.isCurrent());
    const isOpenCurrent = (): boolean => isOwnerCurrent() && isCallerCurrent();
    try {
        const preview = await prepareFilePreview(toVirtualPath(path), run.signal, async (requestedPath, signal) => parseFileBrowserMetadataPayload(await api.fileExplorer.metadata(requestedPath, { includeHash: false, signal })), 'search');
        if (!isOpenCurrent()) return true;
        if (preview === null) return false;
        const { metadata, sourceReference, type: mediaType, headerDescription } = preview;
        const openSourceUrl = buildFileExplorerDeepLink(fileExplorerRevealTarget(metadata.path));
        const readPayload = mediaType === 'text' ? await readFileTextPreview(metadata, owner, run.signal, async (encoding) => parseFileBrowserReadPayload(await api.fileExplorer.readPreview(metadata.path, { signal: run.signal, ...(encoding ? { encoding } : {}) }), metadata.path)) : null;
        if (!isOpenCurrent()) return true;
        if (readPayload) {
            let currentPath = readPayload.path;
            service.open(
                createFileTextPreview(
                    metadata.path,
                    readPayload,
                    {
                        owner,
                        headerDescription,
                        onRequestSave: async (draft, expectedSha256): Promise<ContentPreviewTextSaveResult | null> => {
                            const saveResult = await saveFileExplorerPreviewText(api, currentPath, metadata.mimeType, draft, expectedSha256, isOwnerCurrent);
                            if (saveResult?.sourceReference) {
                                currentPath = saveResult.sourceReference.value;
                            }
                            return saveResult;
                        },
                        onRequestDownload: async (): Promise<void> => await downloadFileExplorerPath(api.fileExplorer, currentPath),
                        onRequestCopy: async (text): Promise<void> => await copyFileExplorerPreviewText(text),
                        onRequestAttach: async (): Promise<void> => await copySoaiPathLinkToClipboard(currentPath),
                        openSourceUrl,
                        onStatePotentiallyChanged: null
                    },
                    metadata.typeId === 'config' && metadata.mimeType === 'text/plain'
                ),
                run
            );
            return true;
        }
        if (mediaType === 'image' || mediaType === 'audio' || mediaType === 'video') {
            service.open(
                createMediaContentPreviewRequest({
                    owner,
                    scope: 'fileExplorer',
                    type: mediaType,
                    headerDescription,
                    title: metadata.name,
                    sourceUrl: buildFileExplorerPreviewUrl(metadata.path, false),
                    imageMetadata: { contentType: metadata.mimeType, contentLength: metadata.size },
                    sourceReference,
                    resolveWorkspacePath: async () => metadata.path,
                    onRequestDownload: async (): Promise<void> => await downloadFileExplorerPath(api.fileExplorer, metadata.path),
                    onRequestAttach: async (): Promise<void> => await copySoaiPathLinkToClipboard(metadata.path),
                    openSourceUrl
                }),
                run
            );
            return true;
        }
        service.open(
            createDocumentOrPdfContentPreviewRequest({
                mimeType: metadata.mimeType,
                contentLength: metadata.size,
                pdfSourceUrl: buildFileExplorerPreviewUrl(metadata.path, false),
                owner,
                scope: 'fileExplorer',
                type: mediaType === 'document' ? 'document' : 'file',
                headerDescription,
                title: metadata.name,
                sourceReference,
                onRequestDownload: async (): Promise<void> => await downloadFileExplorerPath(api.fileExplorer, metadata.path),
                onRequestAttach: async (): Promise<void> => await copySoaiPathLinkToClipboard(metadata.path),
                openSourceUrl
            }),
            run
        );
        return true;
    } catch (error) {
        if (!isOpenCurrent()) {
            return true;
        }
        throw ensureError(error);
    } finally {
        service.finishOpen(run);
    }
};

export { cancelFileExplorerContentPreviewRequest, isFileExplorerContentPreviewApi, openFileExplorerContentPreview };
export type { FileExplorerContentPreviewApi };
