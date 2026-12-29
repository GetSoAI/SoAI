/* SoAI - File explorer page control layer content preview modal controller [frontend/assets/ts/pages/fileexplorer/controllers/FileExplorerContentPreviewModalController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { LifecycleRun } from '@core/lifecycle/lifecycleScope.ts';
import { createFileExplorerImageEdit, type FileExplorerImageEditingHost } from '@pages/fileexplorer/controllers/fileExplorerImageEditingController.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { FileExplorerContentPreviewImageCacheController } from '@pages/fileexplorer/controllers/FileExplorerContentPreviewImageCacheController.ts';
import type { FileBrowserReadPayload, FileBrowserMetadata } from '@core/fileexplorerbrowser/types.ts';
import type { FileTextSaveDraft } from '@core/fileexplorerbrowser/fileTextSaveTransaction.ts';
import { createFileTextPreview, prepareFilePreview, readFileTextPreview } from '@core/fileexplorerbrowser/previewPreparation.ts';
import type { BufferedApiResponse } from '@core/api/bufferedResponse.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { ModalPresenterApi } from '@core/modals/modalPresenter.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { createSaveController, SAVE_HEADER_PRIORITY_MODAL, type SaveController } from '@core/save/public.ts';
import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';
import { CONTENT_PREVIEW_MODAL_ID } from '@core/ui/modals/contentpreview/constants.ts';
import { buildFileExplorerPreviewUrl } from '@core/api/endpoints/fileExplorerPaths.ts';
import { createDocumentOrPdfContentPreviewRequest } from '@core/ui/modals/contentpreview/pdfPreview.ts';
import { createMediaContentPreviewRequest } from '@core/ui/modals/contentpreview/requestFactories.ts';
import { resolveFileExplorerPreviewHeaderDescription } from '@core/ui/modals/contentpreview/headerDescriptions.ts';
import { requireContentPreviewModalService } from '@core/ui/modals/contentpreview/service.ts';
import type { ContentPreviewImageNavigationDirection, ContentPreviewMediaRequest, ContentPreviewTextSaveResult } from '@core/ui/modals/contentpreview/types.ts';
import type { NotificationType } from '@core/ui/notifications/notifications.ts';
import { filenameFromPath } from '@pages/fileexplorer/controllers/fileExplorerOperations.ts';
import { reportFileExplorerOperationFailure } from '@pages/fileexplorer/controllers/fileExplorerHttpErrorController.ts';
import type { FileExplorerControllerHost } from '@pages/fileexplorer/types.ts';
import { createFileExplorerContentPreviewMedia, revokeFileExplorerContentPreviewMediaUrl, type FileExplorerContentPreviewMedia, type FileExplorerContentPreviewMediaType } from '@pages/fileexplorer/controllers/fileExplorerContentPreviewMediaController.ts';
import { copyFileExplorerContentPreviewSoaiLink, copyFileExplorerContentPreviewText } from '@pages/fileexplorer/controllers/fileExplorerContentPreviewTransferController.ts';
import { FileExplorerContentPreviewImageNavigationController } from '@pages/fileexplorer/controllers/FileExplorerContentPreviewImageNavigationController.ts';
import { FileExplorerContentPreviewModalStateController } from '@pages/fileexplorer/controllers/FileExplorerContentPreviewModalStateController.ts';
import { FileExplorerContentPreviewObjectUrlController } from '@pages/fileexplorer/controllers/FileExplorerContentPreviewObjectUrlController.ts';
import { FileExplorerContentPreviewRequestController } from '@pages/fileexplorer/controllers/FileExplorerContentPreviewRequestController.ts';

interface FileExplorerContentPreviewModalHost extends FileExplorerImageEditingHost {
    readonly owner: PresentationOwner;
    requireHTMLElement(selector: string, context?: HTMLElement): HTMLElement;
    modalPresenter: ModalPresenterApi;
    showNotification(message: string, type: NotificationType): void;
    handleError: FileExplorerControllerHost['handleError'];
    readPath(path: string, signal?: AbortSignal, encoding?: 'windows-1252'): Promise<FileBrowserReadPayload>;
    downloadResponse(path: string, signal?: AbortSignal): Promise<BufferedApiResponse>;
    downloadPath(path: string): Promise<void>;
    writeFile(path: string, content: string, digest: string): Promise<void>;
    createFile(path: string, content: string): Promise<void>;
    movePath(sourcePath: string, destinationPath: string, digest: string): Promise<void>;
    getCurrentFolderImagePaths(): readonly string[];
    runWithBoundary(operation: string, task: () => Promise<void>): Promise<void>;
}

class FileExplorerContentPreviewModalController {
    readonly #host: FileExplorerContentPreviewModalHost;
    readonly #save: SaveController;
    readonly #resources = new ResourceTracker();
    readonly #state: FileExplorerContentPreviewModalStateController;
    readonly #imageNavigation: FileExplorerContentPreviewImageNavigationController;
    readonly #objectUrl = new FileExplorerContentPreviewObjectUrlController();
    readonly #imageCache: FileExplorerContentPreviewImageCacheController;
    readonly #previewRequest = new FileExplorerContentPreviewRequestController();
    #wired = false;

    constructor(host: FileExplorerContentPreviewModalHost) {
        this.#host = host;
        this.#imageCache = new FileExplorerContentPreviewImageCacheController(host);
        this.#state = new FileExplorerContentPreviewModalStateController(host);
        this.#imageNavigation = new FileExplorerContentPreviewImageNavigationController({
            getCurrentFolderImagePaths: () => this.#host.getCurrentFolderImagePaths(),
            getCurrentPath: () => this.#previewRequest.currentPath(),
            openPath: async (path: string, direction: ContentPreviewImageNavigationDirection): Promise<void> => {
                await this.#host.runWithBoundary('fileExplorer:contentPreview:imageNavigation', async () => {
                    await this.#show(path, direction);
                });
            }
        });
        this.#save = createSaveController({
            owner: host.owner,
            headerContextId: CONTENT_PREVIEW_MODAL_ID,
            headerPriority: SAVE_HEADER_PRIORITY_MODAL,
            requestContextLabel: 'File Explorer save',
            units: [
                {
                    id: 'fileExplorer.contentPreviewModal',
                    hasChanges: () => this.#state.hasUnsavedChanges(),
                    isValid: () => this.#state.isPendingEditValid(),
                    save: async () => {
                        await requireContentPreviewModalService().requestSave();
                    }
                }
            ]
        });
    }

    invalidatePreparedImages(): void {
        this.#imageCache.clear();
    }

    async show(path: string): Promise<void> {
        this.#imageCache.clear();
        await this.#show(path, null);
    }

    async #show(path: string, imageNavigationDirection: ContentPreviewImageNavigationDirection | null): Promise<void> {
        const normalized = this.#previewRequest.requirePath(path, 'File content preview modal requires a file path');
        const service = requireContentPreviewModalService();
        const run = service.beginOpen(this.#host.owner);
        if (!run) return;
        this.#previewRequest.begin(normalized, run);
        this.#state.invalidatePendingSaveResult();
        try {
            const signal = run.signal;
            const preview = await prepareFilePreview(normalized, signal, (requestedPath, requestSignal) => this.#host.loadMetadata(requestedPath, requestSignal), 'explorer');
            if (!this.#isCurrent(run)) return;
            if (preview === null) throw new Error('File content preview modal requires a file path');
            const { metadata, headerDescription, type } = preview;
            if (type === 'image' || type === 'audio' || type === 'video') {
                await this.#showMedia(normalized, type, run, headerDescription, type === 'image' ? imageNavigationDirection : null, metadata);
                return;
            }
            if (type !== 'text') {
                this.#showDocument(normalized, run, headerDescription, metadata);
                return;
            }
            const result = await readFileTextPreview(metadata, this.#host.owner, signal, (encoding) => this.#host.readPath(normalized, signal, encoding));
            if (!this.#isCurrent(run)) {
                return;
            }
            if (!result) {
                this.#showDocument(normalized, run, headerDescription, metadata);
                return;
            }
            this.#openTextPreview(run, result.path, result, headerDescription, true, false, metadata.typeId === 'config' && metadata.mimeType === 'text/plain');
            const modalRoot = this.#host.modalPresenter.requireElement(CONTENT_PREVIEW_MODAL_ID);
            this.#ensureWired(modalRoot);
            if (result.editable) this.#attachSave(modalRoot);
            else this.#save.attach({ resolveSaveButtons: () => [], enableHeaderAction: false, autoNotifyRoot: null });
            this.#objectUrl.replace(null);
        } catch (error) {
            if (this.#isCurrent(run)) {
                this.#previewRequest.setCurrentPath(this.#state.getPath());
                reportFileExplorerOperationFailure(this.#host, ensureError(error), 'File Explorer preview failed');
            }
        } finally {
            service.finishOpen(run);
        }
    }

    #isCurrent(run: LifecycleRun): boolean {
        return this.#previewRequest.isCurrent(run) && (this.#host.owner.type === 'global' || this.#host.owner.admission.isCurrent());
    }

    #showDocument(path: string, run: LifecycleRun, headerDescription: string, metadata: FileBrowserMetadata): void {
        if (!this.#isCurrent(run)) {
            return;
        }
        const normalized = this.#previewRequest.requirePath(path, 'File content preview modal requires a file path');

        requireContentPreviewModalService().open(
            createDocumentOrPdfContentPreviewRequest({
                mimeType: metadata.mimeType,
                contentLength: metadata.size,
                pdfSourceUrl: buildFileExplorerPreviewUrl(metadata.path, false),
                owner: this.#host.owner,
                scope: 'fileExplorer',
                type: 'document',
                headerDescription,
                title: filenameFromPath(normalized),
                sourceReference: { type: 'path', value: normalized },
                onRequestDownload: async (): Promise<void> => await this.#state.downloadCurrent(),
                onRequestAttach: async (): Promise<void> => await copyFileExplorerContentPreviewSoaiLink(this.#host, this.#state.getPath()),
                openSourceUrl: null
            }),
            run
        );

        this.#state.setTextBaseline(normalized, '', { isNewFile: false });
        const modalRoot = this.#host.modalPresenter.requireElement(CONTENT_PREVIEW_MODAL_ID);
        this.#ensureWired(modalRoot);
        this.#save.attach({ resolveSaveButtons: () => [], enableHeaderAction: false, autoNotifyRoot: modalRoot });
        this.#objectUrl.replace(null);
    }

    async #showMedia(path: string, type: FileExplorerContentPreviewMediaType, run: LifecycleRun, headerDescription: string, imageNavigationDirection: ContentPreviewImageNavigationDirection | null, metadata: FileBrowserMetadata): Promise<void> {
        const signal = run.signal;
        const previewMedia = type === 'image' ? await this.#imageCache.take(metadata, signal) : await createFileExplorerContentPreviewMedia(this.#host, metadata, signal);
        try {
            if (!this.#isCurrent(run)) {
                revokeFileExplorerContentPreviewMediaUrl(previewMedia.sourceUrl);
                return;
            }
            const request = this.#createMediaRequest(path, type, headerDescription, previewMedia);
            const service = requireContentPreviewModalService();
            if (imageNavigationDirection === null) {
                service.open(request, run);
            } else {
                const committed = await service.completeImageNavigation(request, imageNavigationDirection);
                if (!committed) {
                    revokeFileExplorerContentPreviewMediaUrl(previewMedia.sourceUrl);
                    return;
                }
            }
            if (!this.#isCurrent(run)) {
                revokeFileExplorerContentPreviewMediaUrl(previewMedia.sourceUrl);
                return;
            }
            this.#objectUrl.replace(previewMedia.sourceUrl);
            this.#state.setTextBaseline(path, '', { isNewFile: false });
            if (request.imageNavigation) {
                this.#imageCache.warm([request.imageNavigation.previousLoadingPath, request.imageNavigation.nextLoadingPath]);
            }
            const modalRoot = this.#host.modalPresenter.requireElement(CONTENT_PREVIEW_MODAL_ID);
            this.#ensureWired(modalRoot);
            this.#save.attach({ resolveSaveButtons: () => [], enableHeaderAction: false, autoNotifyRoot: modalRoot });
        } catch (error) {
            if (this.#objectUrl.current() !== previewMedia.sourceUrl) {
                revokeFileExplorerContentPreviewMediaUrl(previewMedia.sourceUrl);
            }
            throw ensureError(error);
        }
    }

    #createMediaRequest(path: string, type: FileExplorerContentPreviewMediaType, headerDescription: string | null, media: FileExplorerContentPreviewMedia): ContentPreviewMediaRequest {
        const raster = media.staticImage;
        return createMediaContentPreviewRequest({
            owner: this.#host.owner,
            scope: 'fileExplorer',
            type,
            headerDescription,
            title: filenameFromPath(path),
            sourceUrl: media.sourceUrl,
            imageMetadata: media.imageMetadata,
            imageNavigation: type === 'image' ? this.#imageNavigation.createNavigation() : null,
            imageEdit: raster
                ? createFileExplorerImageEdit(this.#host, path, raster, this.#previewRequest.signal(), (copyPath, blob, exported) => {
                      const sourceUrl = URL.createObjectURL(blob);
                      this.#imageNavigation.recordSavedCopy(path, copyPath);
                      this.#previewRequest.setCurrentPath(copyPath);
                      this.#state.setTextBaseline(copyPath, '', { isNewFile: false });
                      this.#objectUrl.replace(sourceUrl);
                      return this.#createMediaRequest(copyPath, 'image', resolveFileExplorerPreviewHeaderDescription({ typeId: 'pngImage', mimeType: exported.mimeType }), {
                          sourceUrl,
                          imageMetadata: { contentType: exported.mimeType, contentLength: blob.size },
                          staticImage: exported
                      });
                  })
                : 'unavailable',
            resolveWorkspacePath: async () => path,
            sourceReference: { type: 'path', value: path },
            onRequestDownload: async (): Promise<void> => await this.#host.downloadPath(path),
            onRequestAttach: async (): Promise<void> => await copyFileExplorerContentPreviewSoaiLink(this.#host, path),
            openSourceUrl: null
        });
    }

    showNewFile(path: string): void {
        const normalized = this.#previewRequest.requirePath(path, 'New file path is required');
        const service = requireContentPreviewModalService();
        const run = service.beginOpen(this.#host.owner);
        if (!run) return;
        this.#previewRequest.begin(normalized, run);
        this.#openTextPreview(run, normalized, null, null, false, true);
        const modalRoot = this.#host.modalPresenter.requireElement(CONTENT_PREVIEW_MODAL_ID);
        this.#ensureWired(modalRoot);
        this.#attachSave(modalRoot);
        this.#objectUrl.replace(null);
        service.enterEditMode();
    }

    #openTextPreview(run: LifecycleRun, path: string, preview: FileBrowserReadPayload | null, headerDescription: string | null, allowAttach: boolean, isUnsavedDraft: boolean, configuration = false): void {
        const request = createFileTextPreview(
            path,
            preview,
            {
                owner: this.#host.owner,
                headerDescription,
                isUnsavedDraft,
                onRequestSave: async (draft: FileTextSaveDraft, digest): Promise<ContentPreviewTextSaveResult | null> => await this.#applyTextSave(draft, digest),
                onRequestDownload: async (): Promise<void> => await this.#state.downloadCurrent(),
                onRequestCopy: async (text: string): Promise<void> => await copyFileExplorerContentPreviewText(this.#host, text),
                onRequestAttach: allowAttach ? async (): Promise<void> => await copyFileExplorerContentPreviewSoaiLink(this.#host, this.#state.getPath()) : null,
                openSourceUrl: null,
                onStatePotentiallyChanged: () => this.#save.notifyChanged()
            },
            configuration
        );
        requireContentPreviewModalService().open(request, run);
        this.#state.setTextBaseline(path, request.baseline.content, { isNewFile: preview === null });
    }

    dispose(): void {
        this.#previewRequest.clear();
        this.#imageCache.clear();
        this.#objectUrl.revoke();
        this.#resources.cleanup();
        this.#save.dispose();
        this.#state.clear();
        this.#wired = false;
    }

    #ensureWired(modalRoot: HTMLElement): void {
        if (this.#wired) {
            return;
        }
        this.#resources.addEventListener(modalRoot, 'core.modal.close', () => this.#onModalClose());
        this.#wired = true;
    }

    #onModalClose(): void {
        this.#imageNavigation.clearSavedCopy();
        this.#previewRequest.clear();
        this.#imageCache.clear();
        this.#objectUrl.revoke();
        this.#state.clear();
        this.#save.attach({ resolveSaveButtons: () => [], enableHeaderAction: false, autoNotifyRoot: null });
    }

    #attachSave(modalRoot: HTMLElement): void {
        setAriaBusy(modalRoot, false);
        this.#save.attach({
            resolveSaveButtons: () => {
                if (!requireContentPreviewModalService().isEditing()) {
                    return [];
                }
                const candidate = this.#host.requireHTMLElement(modalUiSelector(CONTENT_PREVIEW_MODAL_ID, 'save'), modalRoot);
                return candidate instanceof HTMLButtonElement ? [candidate] : [];
            },
            busyRoots: [modalRoot],
            autoNotifyRoot: modalRoot
        });
    }

    async #applyTextSave(draft: FileTextSaveDraft, digest: string | null): Promise<ContentPreviewTextSaveResult | null> {
        const result = await this.#state.applySave(draft, digest);
        if (result?.sourceReference?.type === 'path') {
            this.#previewRequest.setCurrentPath(result.sourceReference.value);
        }
        return result;
    }
}

export { FileExplorerContentPreviewModalController };
export type { FileExplorerContentPreviewModalHost };
