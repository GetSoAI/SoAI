/* SoAI - Shared UI modal runtime [frontend/assets/ts/core/ui/modals/contentpreview/modalRuntime.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { waitForPendingCodePreviews } from '@core/richtextrenderer/svgCodePreview.ts';
import { withFileShareAction } from '@core/ui/modals/contentpreview/fileShareSource.ts';
import type { FileSharePreparer } from '@core/api/endpoints/fileShares.ts';
import { requireModalPresenter, type ModalPresenterApi } from '@core/modals/modalPresenter.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import { createAbortError, isAbortError } from '@core/errors/abort.ts';
import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import type { SaveController, SaveUnitResult } from '@core/save/public.ts';
import { applyButtonLabels, applyEditingUiState, applyTextEmptyDisableState } from '@core/ui/modals/contentpreview/modalButtons.ts';
import { CONTENT_PREVIEW_MODAL_ID } from '@core/ui/modals/contentpreview/constants.ts';
import { applyContentPreviewHeaderDescription, requireContentPreviewHeaderColorContainer } from '@core/ui/modals/contentpreview/dom.ts';
import { createContentPreviewImageEditMenu, type ContentPreviewImageEditAccess } from '@core/ui/modals/contentpreview/imageEditMenu.ts';
import { createContentPreviewImageEditing } from '@core/ui/modals/contentpreview/imageEditing.ts';
import { createContentPreviewMediaController } from '@core/ui/modals/contentpreview/mediaController.ts';
import { bindContentPreviewSave, requestContentPreviewTextSave } from '@core/ui/modals/contentpreview/saveFlow.ts';
import { normalizeContentPreviewOpenRequest } from '@core/ui/modals/contentpreview/requestValidation.ts';
import { createClosedContentPreviewSessionState, enterContentPreviewTextEditMode, exitContentPreviewTextEditMode, isContentPreviewTextSessionState, openContentPreviewSessionState, type ContentPreviewSessionState } from '@core/ui/modals/contentpreview/sessionState.ts';
import { createContentPreviewRenderer, clearContentPreviewHeaderColorToolkit } from '@core/ui/modals/contentpreview/sessionRendering.ts';
import { wireContentPreviewModalEvents, runContentPreviewAsyncAction } from '@core/ui/modals/contentpreview/modalWiring.ts';
import { createContentPreviewRuntimeActions } from '@core/ui/modals/contentpreview/runtimeActions.ts';
import { createContentPreviewTextController } from '@core/ui/modals/contentpreview/textController.ts';
import type { ContentPreviewImageNavigation, ContentPreviewImageNavigationDirection, ContentPreviewMediaRequest, ContentPreviewOpenRequest, ContentPreviewTextRequest } from '@core/ui/modals/contentpreview/types.ts';
import type { ContentPreviewServiceApi } from '@core/ui/modals/contentpreview/serviceApi.ts';
import { attachBeforeCloseConfirmationGuard } from '@core/modals/closeGuard.ts';
import { showUnsavedChangesConfirmation } from '@core/modals/unsavedChangesConfirmation.ts';

export const createContentPreviewModalRuntime = (prepareShare: FileSharePreparer, imageEditAccess: ContentPreviewImageEditAccess): ContentPreviewServiceApi => {
    const resources = new ResourceTracker();
    const modalPresenter: ModalPresenterApi = requireModalPresenter();

    const textController = createContentPreviewTextController(resources);
    const imageEditing = createContentPreviewImageEditing();
    const mediaController = createContentPreviewMediaController(resources, {
        requestClose: () => runContentPreviewAsyncAction('imageDismiss', handleClose),
        requestNavigation: (direction) => runContentPreviewAsyncAction('imageSwipe', direction === 'previous' ? actions.handleImagePrevious : actions.handleImageNext)
    });
    const renderer = createContentPreviewRenderer(textController, mediaController);

    let discardConfirmationPending = false;
    let wired = false;
    let sessionState: ContentPreviewSessionState = createClosedContentPreviewSessionState();
    let saveController: SaveController | null = null;
    const sessionSequence = new SequenceToken();
    const pendingOpen = new LifecycleScope();
    const saving = (): boolean => sessionState.mode === 'busySave' || imageEditing.isBusy() || saveController?.isSaving() === true;

    const requireModalRoot = (): HTMLElement => modalPresenter.requireElement(CONTENT_PREVIEW_MODAL_ID);

    const getCurrentRequest = (): ContentPreviewOpenRequest | null => sessionState.request;
    const getCurrentTextRequest = (): ContentPreviewTextRequest | null => (isContentPreviewTextSessionState(sessionState) ? sessionState.request : null);

    const getCurrentImageNavigation = (): ContentPreviewImageNavigation | null => {
        const request = getCurrentRequest();
        if (request?.type !== 'image' || imageEditing.isEditing()) {
            return null;
        }
        return request.imageNavigation ?? null;
    };

    const notifyPotentialChange = (): void => {
        saveController?.notifyChanged();
        getCurrentTextRequest()?.onStatePotentiallyChanged?.();
    };

    const enterEditMode = (): void => {
        pendingOpen.abort();
        const request = getCurrentRequest();
        if (request?.type !== 'text' || !request.editable || textController.isEditing()) return;
        const modalRoot = requireModalRoot();
        request.colorToolkit?.mountHeaderColorToolkit(requireContentPreviewHeaderColorContainer(modalRoot));
        textController.enterEditMode(modalRoot, request);
        sessionState = enterContentPreviewTextEditMode(sessionState);
        applyEditingUiState(modalRoot, request, true);
        notifyPotentialChange();
    };

    const exitEditMode = (): void => {
        const request = getCurrentTextRequest();
        if (!request || !textController.isEditing() || sessionState.mode === 'busySave') {
            return;
        }
        const modalRoot = requireModalRoot();
        textController.exitEditMode(modalRoot, request);
        clearContentPreviewHeaderColorToolkit(modalRoot, request);
        sessionState = exitContentPreviewTextEditMode(sessionState);
        applyEditingUiState(modalRoot, request, false);
        applyTextEmptyDisableState(modalRoot, request);
        notifyPotentialChange();
    };

    const captureCloseValidity = (): (() => boolean) => {
        const capturedSession = sessionState;
        const imageRevision = imageEditing.revision();
        const capturedDraft = textController.getDraftSnapshot(requireModalRoot());
        return (): boolean => {
            if (sessionState !== capturedSession || sessionState.mode === 'busySave' || imageEditing.isBusy() || imageEditing.revision() !== imageRevision) {
                return false;
            }
            const currentDraft = textController.getDraftSnapshot(requireModalRoot());
            return currentDraft?.title === capturedDraft?.title && currentDraft?.content === capturedDraft?.content && currentDraft?.selectedColor === capturedDraft?.selectedColor;
        };
    };

    const confirmDraftDiscard = async (): Promise<boolean> => {
        if (saving() || discardConfirmationPending) {
            return false;
        }
        if (!textController.hasDraftChanges() && !imageEditing.isDirty()) {
            return true;
        }
        const request = getCurrentRequest();
        if (!request) return false;
        const isStillValid = captureCloseValidity();
        discardConfirmationPending = true;
        try {
            return (await showUnsavedChangesConfirmation({ owner: request.owner })) && isStillValid();
        } catch (error) {
            if (isAbortError(error)) return false;
            throw error;
        } finally {
            discardConfirmationPending = false;
        }
    };

    const handleClose = async (): Promise<void> => {
        pendingOpen.abort();
        const isStillValid = captureCloseValidity();
        if (imageEditing.isEditing()) {
            if ((await confirmDraftDiscard()) && isStillValid()) imageEditing.dispose(true);
            return;
        }
        if (textController.isEditing()) {
            if (!(await confirmDraftDiscard()) || !isStillValid()) {
                return;
            }
            const discardsWholeSession = getCurrentTextRequest()?.isUnsavedDraft === true;
            exitEditMode();
            if (!discardsWholeSession) {
                return;
            }
        }
        modalPresenter.close(CONTENT_PREVIEW_MODAL_ID, { reason: 'trigger' });
    };

    const requestTextSave = async (): Promise<SaveUnitResult> => {
        pendingOpen.abort();
        const request = getCurrentTextRequest();
        if (!request) {
            return;
        }
        const modalRoot = requireModalRoot();
        return await requestContentPreviewTextSave({
            modalRoot,
            request,
            textController,
            getCurrentTextRequest,
            getSessionState: (): ContentPreviewSessionState => sessionState,
            setSessionState: (state: ContentPreviewSessionState): void => {
                sessionState = state;
            },
            notifyPotentialChange
        });
    };

    const requestSave = async (): Promise<void> => {
        await saveController?.requestSave();
    };

    const actions = createContentPreviewRuntimeActions({
        getCurrentRequest,
        getCurrentTextRequest,
        getCurrentImageNavigation,
        beginImageNavigation: (direction: ContentPreviewImageNavigationDirection, loadingLabel: string): void => mediaController.beginImageNavigation(direction, loadingLabel),
        cancelImageNavigation: (): void => mediaController.cancelImageNavigation(),
        requireModalRoot,
        textController
    });

    const imageEditMenu = createContentPreviewImageEditMenu({ access: imageEditAccess, imageEditing, mediaController, getCurrentRequest, requireModalRoot, prepare: actions.prepareImageEdit, cancelPendingOpen: () => pendingOpen.abort(), installSavedCopy: (saved) => installRequest(saved), notifyPotentialChange });

    const wireOnce = (modalRoot: HTMLElement): void => {
        if (wired) {
            return;
        }
        wired = true;

        wireContentPreviewModalEvents({
            resources,
            modalRoot,
            handleClose,
            handleDownload: actions.handleDownload,
            handleCopy: actions.handleCopy,
            handleAttach: actions.handleAttach,
            handleOpenSource: actions.handleOpenSource,
            enterEditMode,
            handleEditInStudio: imageEditMenu.editInStudio,
            handleDrawOnImage: imageEditMenu.drawOnImage,
            requestSave,
            handleEnhance: actions.handleEnhance,
            handleImageAction: actions.handleImageAction,
            canNavigateImage: (): boolean => modalPresenter.isOpen(CONTENT_PREVIEW_MODAL_ID) && getCurrentImageNavigation() !== null,
            handleImagePrevious: actions.handleImagePrevious,
            handleImageNext: actions.handleImageNext,
            shouldHandleInput: (): boolean => getCurrentTextRequest() !== null && textController.isEditing() && sessionState.mode !== 'busySave',
            handleInput: (): void => {
                textController.getDraftSnapshot(modalRoot);
                notifyPotentialChange();
            }
        });

        resources.addEventListener(modalRoot, 'core.modal.close', () => {
            pendingOpen.abort();
            sessionSequence.invalidate();
            const request = getCurrentRequest();
            actions.resetImageNavigation();
            imageEditMenu.close();
            sessionState = createClosedContentPreviewSessionState();
            if (request?.type === 'image') mediaController.cancelImageNavigation();
            imageEditing.dispose();
            renderer.close(modalRoot, request);
            saveController?.notifyChanged();
        });

        resources.track(
            attachBeforeCloseConfirmationGuard({
                modal: modalRoot,
                presenter: modalPresenter,
                modalId: CONTENT_PREVIEW_MODAL_ID,
                shouldConfirmClose: (): boolean => saving() || imageEditing.isDirty() || textController.hasDraftChanges(),
                confirmClose: confirmDraftDiscard,
                captureCloseValidity
            })
        );
    };

    const prepareRequest = (request: ContentPreviewOpenRequest): ContentPreviewOpenRequest => withFileShareAction(normalizeContentPreviewOpenRequest(request), prepareShare);

    const installRequest = (request: ContentPreviewOpenRequest): void => {
        const normalizedRequest = prepareRequest(request);
        const modalRoot = requireModalRoot();
        wireOnce(modalRoot);
        renderer.finishExit(modalRoot);
        const previousRequest = getCurrentRequest();
        if (modalPresenter.isOpen(CONTENT_PREVIEW_MODAL_ID) && previousRequest && previousRequest.owner !== normalizedRequest.owner) throw new Error('Content preview is owned by another presentation');
        actions.resetImageNavigation();
        sessionState = openContentPreviewSessionState(normalizedRequest);
        saveController?.dispose();
        const sessionToken = sessionSequence.next();
        saveController = bindContentPreviewSave({
            modalRoot,
            owner: normalizedRequest.owner,
            text: normalizedRequest.type === 'text',
            isCurrent: () => sessionSequence.isActive(sessionToken),
            hasChanges: () => (getCurrentTextRequest() !== null && textController.hasDraftChanges()) || imageEditing.isDirty(),
            isValid: () => {
                if (imageEditing.isEditing()) return imageEditing.canSave();
                const request = getCurrentTextRequest();
                return sessionState.mode !== 'busySave' && Boolean(request?.editable && request.onRequestSave);
            },
            save: () => (imageEditing.isEditing() ? imageEditing.requestSave() : requestTextSave())
        });
        imageEditMenu.open(normalizedRequest);
        renderer.render(modalRoot, normalizedRequest, previousRequest);

        const present = (): void => {
            if (!sessionSequence.isActive(sessionToken) || (normalizedRequest.owner.type !== 'global' && !normalizedRequest.owner.admission.isActive())) return;
            modalPresenter.open(CONTENT_PREVIEW_MODAL_ID, { owner: normalizedRequest.owner, startFullscreen: normalizedRequest.type === 'image' ? normalizedRequest.startFullscreen : undefined });
            saveController?.notifyChanged();
        };
        const pending = normalizedRequest.type === 'text' ? waitForPendingCodePreviews(modalRoot) : null;
        if (pending) runContentPreviewAsyncAction('open', () => pending.then(present));
        else present();
    };

    return {
        beginOpen: (owner) => {
            const run = pendingOpen.begin();
            const previous = getCurrentRequest();
            if (saving() || discardConfirmationPending || imageEditing.isEditing() || textController.isEditing() || (owner.type !== 'global' && !owner.admission.isCurrent()) || (previous && previous.owner !== owner && modalPresenter.isOpen(CONTENT_PREVIEW_MODAL_ID))) {
                pendingOpen.abort();
                return null;
            }
            return run;
        },
        finishOpen: (run) => pendingOpen.complete(run),
        open: (request, run): void => {
            if (run && (!pendingOpen.isCurrent(run) || (request.owner.type !== 'global' && !request.owner.admission.isCurrent()))) throw createAbortError();
            if (run) pendingOpen.complete(run);
            else pendingOpen.abort();
            if (saving() || textController.hasDraftChanges() || discardConfirmationPending) throw createAbortError();
            if (imageEditing.isEditing()) throw new Error('Content preview has an active image editor');
            installRequest(request);
        },
        completeImageNavigation: async (request: ContentPreviewMediaRequest, direction: ContentPreviewImageNavigationDirection): Promise<boolean> => {
            const normalizedRequest = prepareRequest(request);
            if (sessionState.mode === 'closed' || imageEditing.isEditing()) return false;
            if (normalizedRequest.type !== 'image') {
                throw new Error('Image navigation completion requires an image request');
            }
            const modalRoot = requireModalRoot();
            const previousSession = sessionState;
            const committed = await mediaController.completeImageNavigation(modalRoot, normalizedRequest, direction);
            if (!committed || sessionState !== previousSession) {
                return false;
            }
            sessionState = openContentPreviewSessionState(normalizedRequest);
            applyButtonLabels(modalRoot, normalizedRequest.labels);
            imageEditMenu.applyAvailability(normalizedRequest);
            applyEditingUiState(modalRoot, normalizedRequest, false);
            applyContentPreviewHeaderDescription(modalRoot, normalizedRequest.headerDescription);
            saveController?.notifyChanged();
            return true;
        },
        close: (source): void => {
            const request = getCurrentRequest();
            if (source && (request?.owner !== source.owner || request.shareSource?.type !== 'download' || request.shareSource.url !== source.downloadUrl)) return;
            pendingOpen.abort();
            if (saving()) return;
            if (!modalPresenter.isOpen(CONTENT_PREVIEW_MODAL_ID)) sessionSequence.invalidate();
            modalPresenter.close(CONTENT_PREVIEW_MODAL_ID, { reason: 'trigger' });
        },
        isOpen: (): boolean => modalPresenter.isOpen(CONTENT_PREVIEW_MODAL_ID),
        isEditing: (): boolean => sessionState.mode !== 'closed' && (textController.isEditing() || imageEditing.isEditing()),
        enterEditMode,
        exitEditMode,
        hasTextDraftChanges: (): boolean => getCurrentTextRequest() !== null && textController.hasDraftChanges(),
        getTextDraftSnapshot: (): ReturnType<ContentPreviewServiceApi['getTextDraftSnapshot']> => {
            return getCurrentTextRequest() ? textController.getDraftSnapshot(requireModalRoot()) : null;
        },
        requestSave,
        setTextSelectedColor: (color: string | null): void => {
            const request = getCurrentTextRequest();
            if (!request || sessionState.mode === 'busySave') {
                return;
            }
            const modalRoot = requireModalRoot();
            textController.setSelectedColor(modalRoot, color);
            notifyPotentialChange();
        }
    };
};
