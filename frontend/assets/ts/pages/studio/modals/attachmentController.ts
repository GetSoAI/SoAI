/* SoAI - Studio image attachment dialog and workspace acquisition [frontend/assets/ts/pages/studio/modals/attachmentController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { buildFileExplorerPreviewUrl } from '@core/api/endpoints/fileExplorerPaths.ts';
import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import { createAbortSignalScope } from '@core/errors/abort.ts';
import { resolveFileEntryIconName } from '@core/fileexplorerbrowser/entryIconResolution.ts';
import { resolveFileEntryTypeLabel } from '@core/fileexplorerbrowser/entryTypeLabels.ts';
import { showFolderPickerModal } from '@core/fileexplorerbrowser/folderPickerModal.ts';
import { parseFileBrowserLoadResponse } from '@core/fileexplorerbrowser/parsing.ts';
import type { FileBrowserEntry, FileBrowserTaskObserver } from '@core/fileexplorerbrowser/types.ts';
import { i18n } from '@core/i18n/index.ts';
import { requireModalPresenter } from '@core/modals/modalPresenter.ts';
import { formatBytes } from '@core/primitives/byteSize.ts';
import { createStudioImagePreview, NO_STUDIO_IMAGE_EDITING, studioWorkspaceShareSource } from '@pages/studio/modals/imagePreviewDomain.ts';
import { requireContentPreviewModalService } from '@core/ui/modals/contentpreview/service.ts';
import { ATTACH_MODAL_ACTIONS, AttachBrowseController, AttachLinkController, AttachModalController, AttachUploadController, createAttachBrowseElements, createAttachLinkElements, createAttachUploadElements, type AttachBrowseResult, type AttachModalContent, type AttachModalSessionContext, type AttachModalTab } from '@features/attachmodal/public.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioImageIntakeCapture } from '@pages/studio/contracts/imageInputDomain.ts';
import type { ImageInputsController, StudioInputTarget } from '@pages/studio/controllers/ImageInputsController.ts';
import { requireStudioChild } from '@pages/studio/dom.ts';
import { STUDIO_ATTACHMENT_MODAL, STUDIO_ATTACHMENT_TABS } from '@pages/studio/modals/attachmentModal.ts';
import { acquireWorkspaceImages, resolveWorkspaceImageLinks } from '@pages/studio/services/workspaceImageIntakeDomain.ts';
import { showStudioInlineWarning } from '@pages/studio/rendering/composerElementsWidget.ts';

const BROWSE_PAGE_SIZE = 100;
type ImageBrowseResult = AttachBrowseResult & { path: string; mimeType: string };

const browseResult = (entry: FileBrowserEntry): ImageBrowseResult => ({
    key: entry.path,
    path: entry.path,
    mimeType: entry.mimeType,
    title: entry.name,
    status: entry.path,
    directory: entry.isDirectory ? { path: entry.path, attachable: false } : undefined,
    iconName: resolveFileEntryIconName(entry),
    typeLabel: resolveFileEntryTypeLabel(entry.typeId),
    sizeLabel: entry.isDirectory ? '-' : formatBytes(entry.size, 1),
    sortSize: entry.size,
    modifiedLabel: entry.modifiedAt,
    sortModified: entry.modifiedAtTimestamp
});

const createStudioAttachmentController = (host: StudioPageHost, inputs: ImageInputsController, awaitTask: FileBrowserTaskObserver) => {
    const presenter = requireModalPresenter();
    let captureIntake: StudioImageIntakeCapture = (signal, reportWarning) => inputs.captureIntake('references', signal, reportWarning);
    let cameraAllowed = false;
    const isAvailable = (tab: AttachModalTab): boolean => {
        if (tab === 'browse' || tab === 'soaiLink') return host.state.access.readFiles;
        return host.state.access.submit && (tab === 'upload' || (tab === 'camera' && cameraAllowed));
    };
    const createContent = ({ modal, signal, isCurrent }: AttachModalSessionContext): AttachModalContent => {
        const warning = requireStudioChild(modal, '[data-studio-ref="intake-warning"]', HTMLElement);
        setPresenceHidden(warning, true, { animate: false });
        const reportWarning = (message: string): void => {
            if (isCurrent()) showStudioInlineWarning(warning, message);
        };
        const intake = captureIntake(signal, reportWarning);
        const selections = new SequenceToken();
        const captureSelection = (): (() => boolean) => {
            setPresenceHidden(warning, true);
            const revision = selections.next();
            const ownsIntake = intake.beginSelection?.();
            return () => isCurrent() && selections.isActive(revision) && ownsIntake?.() !== false;
        };
        const api = host.api.fileExplorer;
        const linkElements = createAttachLinkElements(modal);
        linkElements.input.value = '';
        const closeAccepted = (): void => {
            if (isCurrent()) presenter.close(STUDIO_ATTACHMENT_MODAL, { force: true, reason: 'attachment-accepted' });
        };
        const links = new AttachLinkController(
            {
                invalidMessage: () => i18n.t('studio.references.soaiLinkHint'),
                accepted: closeAccepted,
                captureLookup: () => {
                    const ownsSelection = captureSelection();
                    return async (_value, lookupSignal, isLookupCurrent, tokens) => {
                        const selection = { signal: lookupSignal, isCurrent: () => isLookupCurrent() && ownsSelection() && intake.isCurrent() && isAvailable('soaiLink') };
                        const images = await resolveWorkspaceImageLinks(api, tokens, intake, selection, reportWarning);
                        return images !== null && (await acquireWorkspaceImages(api, intake, inputs.digest, images, selection));
                    };
                },
                run: (task) => host.run('StudioAttachmentSoaiLink', task)
            },
            linkElements,
            signal
        );
        const uploadElements = createAttachUploadElements(modal);
        const browseElements = createAttachBrowseElements(modal);
        const input = host.documentRef.createElement('input');
        input.type = 'file';
        input.accept = intake.types.join(',');
        input.multiple = intake.capacity > 1;
        const acquireFiles = async (files: File[]): Promise<void> => {
            if (files.length === 0 || !intake.isCurrent() || !isAvailable('upload')) return;
            const ownsSelection = captureSelection();
            if (await intake.acquire(files, undefined, ownsSelection)) closeAccepted();
        };
        input.addEventListener(
            'change',
            () => {
                const files = Array.from(input.files ?? []);
                input.value = '';
                host.run('StudioAttachmentUpload', () => acquireFiles(files));
            },
            { signal }
        );
        modal.addEventListener(
            'paste',
            (event) => {
                if (!(event instanceof ClipboardEvent)) return;
                const files = Array.from(event.clipboardData?.files ?? []);
                if (files.length === 0) return;
                event.preventDefault();
                host.run('StudioAttachmentPaste', () => acquireFiles(files));
            },
            { signal }
        );
        const upload = new AttachUploadController(
            {
                isEnabled: () => intake.isCurrent() && isAvailable('upload'),
                allowFolders: false,
                beforePicker: () => {},
                fileInput: () => input,
                folderInput: () => input,
                captureUpload: () => acquireFiles,
                classifyDrop: () => 'file',
                run: (task) => host.run('StudioAttachmentDrop', task),
                setTimer: host.setTimer,
                clearTimer: (timer) => host.clearTimer(timer ?? null)
            },
            uploadElements,
            signal
        );
        let download: AbortController | null = null;
        const abortActions = (): void => {
            download?.abort();
            download = null;
        };
        const browse: AttachBrowseController<ImageBrowseResult> = new AttachBrowseController(
            {
                hasOwner: () => intake.isCurrent() && isAvailable('browse'),
                captureScope: () => ({ signal, isCurrent: intake.isCurrent }),
                captureSearch: () => ({
                    search: async (query, path, requestSignal) => {
                        const entries = query === '' ? await api.list({ path, limit: BROWSE_PAGE_SIZE, signal: requestSignal }) : await api.search({ path, query, limit: BROWSE_PAGE_SIZE, signal: requestSignal });
                        if (!intake.isCurrent() || !isAvailable('browse')) return { type: 'superseded', refresh: false };
                        const listing = parseFileBrowserLoadResponse(entries, query, path);
                        return { type: 'ready', results: listing.entries.filter((entry) => entry.isDirectory || intake.types.includes(entry.mimeType)).map(browseResult) };
                    }
                }),
                activateWorkspace: () => {},
                deactivateWorkspace: () => {},
                showDirectory: (path) => (browseElements.workspacePathInput.value = path),
                openWorkspacePathPicker: async (path) => {
                    const result = await showFolderPickerModal({
                        owner: host.owner,
                        source: { type: 'workspace', api, awaitTask },
                        title: i18n.t('chat.configuration.filesFolder.pickerTitle'),
                        message: i18n.t('chat.configuration.filesFolder.pickerMessage'),
                        initialVirtualPath: path,
                        signal
                    });
                    return intake.isCurrent() && result?.resultType === 'selected' ? result.virtualPath : null;
                },
                preview: async (result, isCurrent) => {
                    if (!isCurrent()) return;
                    requireContentPreviewModalService().open(
                        createStudioImagePreview(
                            host,
                            { type: 'workspace', path: result.path, url: buildFileExplorerPreviewUrl(result.path, false), shareSource: studioWorkspaceShareSource(result.path) },
                            {
                                title: result.title,
                                headerDescription: result.sizeLabel,
                                imageMetadata: { contentType: result.mimeType, contentLength: result.sortSize },
                                ...NO_STUDIO_IMAGE_EDITING
                            }
                        )
                    );
                },
                attach: async (result, isCurrent) => {
                    if (!isCurrent() || !intake.isCurrent() || !isAvailable('browse')) return false;
                    const ownsSelection = captureSelection();
                    abortActions();
                    const controller = new AbortController();
                    download = controller;
                    const scope = createAbortSignalScope([signal, controller.signal]);
                    try {
                        const selection = { signal: scope.signal, isCurrent: () => !scope.signal.aborted && isCurrent() && ownsSelection() && intake.isCurrent() && isAvailable('browse') };
                        return await acquireWorkspaceImages(api, intake, inputs.digest, [{ ...result, name: result.title }], selection);
                    } finally {
                        if (download === controller) download = null;
                        scope.cleanup();
                    }
                },
                abortActions,
                run: host.run
            },
            browseElements,
            signal
        );
        browseElements.searchInput.addEventListener('input', () => browse.handleInput(), { signal });
        return {
            activate: (tab) => {
                if (tab === 'browse') browse.activate();
                if (tab === 'upload') upload.activate();
                if (tab === 'soaiLink') links.activate();
            },
            deactivate: () => {
                selections.invalidate();
                setPresenceHidden(warning, true);
                browse.deactivate();
                upload.deactivate();
                links.deactivate();
            },
            captureCamera: () => {
                const ownsSelection = captureSelection();
                const canAcquire = (): boolean => ownsSelection() && intake.isCurrent() && isAvailable('camera');
                return { close: 'after-accept', scope: { signal, isCurrent: canAcquire }, submit: (file, isCaptureCurrent) => intake.acquire([file], undefined, () => isCaptureCurrent() && canAcquire()) };
            },
            handleAction: async (action, element, event): Promise<boolean> => {
                if (action === ATTACH_MODAL_ACTIONS.CHOOSE_UPLOAD || action === ATTACH_MODAL_ACTIONS.CHOOSE_FILE) upload.openFiles();
                await browse.handleAction(action, element, event);
                if (action === ATTACH_MODAL_ACTIONS.BROWSE_ATTACH && (await browse.attachSelected())) closeAccepted();
                return false;
            }
        };
    };
    const controller = new AttachModalController({
        modalId: STUDIO_ATTACHMENT_MODAL,
        owner: host.owner,
        policy: { enabledTabs: STUDIO_ATTACHMENT_TABS, acceptedMedia: ['image'], allowFolders: false },
        presenter,
        signal: host.signal,
        isAvailable,
        disabledLabel: (tab) => (tab === 'camera' && !cameraAllowed ? i18n.t('chat.attachModal.cameraDisabled') : i18n.t('studio.blocking.notAllowed')),
        counts: () => ({ upload: 0, camera: 0, browse: 0, soaiLink: 0, knowledge: 0 }),
        subscribeChanges: () => () => {},
        createContent,
        removeAll: async () => {},
        run: host.run,
        reportCleanupFailure: (error) => host.feedback.handle(error, 'StudioAttachmentCleanup')
    });
    const open = (capture: StudioImageIntakeCapture, allowCamera: boolean): void => {
        if (presenter.isOpen(STUDIO_ATTACHMENT_MODAL) || !host.canMutate()) return;
        if (!isAvailable('upload') && !isAvailable('browse')) {
            host.feedback.warning(i18n.t('studio.blocking.notAllowed'));
            return;
        }
        captureIntake = capture;
        cameraAllowed = allowCamera;
        controller.open({ initialTab: isAvailable('upload') ? 'upload' : 'browse' });
    };
    return {
        openImage: (target: StudioInputTarget): void => {
            const intake = inputs.captureIntake(target);
            if (intake.capacity > 0) open((signal, reportWarning) => inputs.captureIntake(target, signal, reportWarning), intake.types.includes('image/jpeg'));
            else host.feedback.warning(i18n.t('studio.references.full'));
        },
        openMask: (capture: StudioImageIntakeCapture) => open(capture, false)
    };
};

export { createStudioAttachmentController };
