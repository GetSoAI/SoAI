/* SoAI - Drawing editor mounted in the existing image preview [frontend/assets/ts/core/ui/modals/contentpreview/imageEditing.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, removeWithPresence } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { DrawingEditor } from '@core/drawing/DrawingEditor.ts';
import { DRAWING_LIMITS } from '@core/drawing/drawingCatalog.ts';
import { requireDrawingElement, setDrawingControlPresence } from '@core/drawing/editorDom.ts';
import { renderDrawingToolbar } from '@core/drawing/editorMarkup.ts';
import { fitsDrawingSurface } from '@core/drawing/sourceGeometry.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { ElementResizeRedrawWatcher } from '@core/layout/elementResizeRedraw.ts';
import { i18n } from '@core/i18n/index.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import type { SaveUnitResult } from '@core/save/public.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';
import { CONTENT_PREVIEW_MODAL_ID } from '@core/ui/modals/contentpreview/constants.ts';
import { requireContentPreviewEditButton, requireContentPreviewFooterCloseButton, requireContentPreviewHeaderCloseButton } from '@core/ui/modals/contentpreview/dom.ts';
import { applyEditingUiState } from '@core/ui/modals/contentpreview/modalButtons.ts';
import type { ContentPreviewImageViewerController } from '@core/ui/modals/contentpreview/imageViewer.ts';
import type { ContentPreviewImageEdit, ContentPreviewMediaRequest } from '@core/ui/modals/contentpreview/types.ts';
import { showNotification } from '@core/ui/notifications/notifications.ts';

type ImageEditSession = Readonly<{ editor: DrawingEditor; dispose: (restoreFocus: boolean) => void }>;

const createContentPreviewImageEditing = () => {
    let active: ImageEditSession | null = null;
    let revision = 0;

    const dispose = (restoreFocus = false): void => {
        const session = active;
        active = null;
        session?.dispose(restoreFocus);
    };

    const start = (root: HTMLElement, request: ContentPreviewMediaRequest, config: ContentPreviewImageEdit, viewer: ContentPreviewImageViewerController | null, commit: (saved: ContentPreviewMediaRequest) => void, notifyChanged: () => void): void => {
        if (active) return;
        if (!fitsDrawingSurface(config.encodedWidth, config.encodedHeight, config.limits)) {
            showNotification(i18n.t('drawing.tooLarge'), 'error');
            return;
        }
        const surface = viewer?.getEditorSurface();
        if (!viewer || !surface) return;
        const { image, info, stage, viewport } = surface;
        const width = image.naturalWidth;
        const height = image.naturalHeight;
        if (!fitsDrawingSurface(width, height, config.limits)) {
            showNotification(i18n.t('drawing.tooLarge'), 'error');
            return;
        }
        const close = requireContentPreviewFooterCloseButton(root);
        const headerClose = requireContentPreviewHeaderCloseButton(root);
        const saveButton = requireDrawingElement(root, modalUiSelector(CONTENT_PREVIEW_MODAL_ID, 'save-copy'), HTMLButtonElement);
        const documentRef = root.ownerDocument;
        dom.resolve('.content-preview-image-drawing-tools', info)?.remove();
        const normalInfo = Array.from(info.children).filter((element): element is HTMLElement => element instanceof HTMLElement);
        const toolbar = documentRef.createElement('div');
        toolbar.className = 'content-preview-image-drawing-tools';
        toolbar.dataset['presenceVisualOnly'] = '';
        toolbar.dataset['presenceDefaults'] = '';
        dom.setHTML(toolbar, renderDrawingToolbar(CONTENT_PREVIEW_MODAL_ID, { pan: true, clear: true, adaptivePalette: true }), { escape: false });
        const canvas = documentRef.createElement('canvas');
        canvas.className = 'drawing-canvas content-preview-image-drawing-canvas';
        canvas.setAttribute('role', 'img');
        canvas.setAttribute('aria-label', i18n.t('chat.sketch.canvasLabel'));
        const lifetime = new AbortController();
        const paletteResize = new ElementResizeRedrawWatcher();
        const swatchColumns = dom.resolveAll('.drawing-swatch-column', toolbar).filter((element): element is HTMLElement => element instanceof HTMLElement);
        const drawingToolbar = requireDrawingElement(toolbar, '.drawing-toolbar', HTMLElement);
        const updatePalette = (animate: boolean): void => {
            const columns = Number(getComputedStyleStrict(drawingToolbar).getPropertyValue('--drawing-swatch-columns'));
            swatchColumns.forEach((column, index) => {
                const visible = index < columns;
                if (animate) setDrawingControlPresence(column, visible);
                else {
                    column.hidden = !visible;
                    column.inert = !visible;
                }
            });
        };
        const clear = (restoreFocus: boolean): void => {
            lifetime.abort();
            paletteResize.disconnect();
            canvas.remove();
            removeWithPresence(toolbar);
            for (const element of normalInfo) element.inert = false;
            viewer.setEditorInteraction(null);
            viewer.setEditorMode('view');
            applyEditingUiState(root, request, false);
            setDrawingControlPresence(saveButton, false);
            setControlDisabledState(close, false);
            setControlDisabledState(headerClose, false);
            setAriaBusy(root, false);
            notifyChanged();
            if (restoreFocus) requireContentPreviewEditButton(root).focus({ preventScroll: true });
        };
        try {
            insertWithPresence(info, toolbar);
            updatePalette(false);
            paletteResize.observe(toolbar, () => updatePalette(true));
            stage.append(canvas);
            let panning = false;
            const editor = new DrawingEditor(
                { id: CONTENT_PREVIEW_MODAL_ID, root, canvas, layer: stage, viewport, saveButton },
                {
                    surface: { width, height, source: { type: 'image', image } },
                    surfaceLimits: config.limits,
                    historyLimits: DRAWING_LIMITS,
                    signal: lifetime.signal,
                    panAvailable: true,
                    canInteract: () => !root.inert,
                    onPanChange: (pan) => {
                        panning = pan;
                        viewer.setEditorMode(pan ? 'pan' : 'draw');
                    },
                    onDraftChange: (draft) => {
                        revision += 1;
                        viewer.setEditorMode(!draft.busy && panning ? 'pan' : 'draw');
                        setControlDisabledState(close, draft.busy);
                        setControlDisabledState(headerClose, draft.busy);
                        setAriaBusy(root, draft.busy);
                        notifyChanged();
                    },
                    onSaveError: config.onSaveError,
                    save: async (blob, signal) => {
                        const saved = await config.save(blob, signal);
                        if (signal.aborted) {
                            saved.onSourceUrlRelease?.();
                            return;
                        }
                        const imageViewportTransform = viewer.getTransform();
                        dispose();
                        commit({ ...saved, imageViewportTransform });
                    }
                }
            );
            active = { editor, dispose: clear };
            viewer.setEditorInteraction({ isInteractionIdle: () => editor.isInteractionIdle(), cancelTouchStroke: (pointerId) => editor.cancelTouchStroke(pointerId) });
            applyEditingUiState(root, request, true);
            setDrawingControlPresence(saveButton, true);
            for (const element of normalInfo) element.inert = true;
            editor.focus();
            notifyChanged();
        } catch (error) {
            clear(true);
            errorHandler.error('ContentPreviewModal', 'Image editor could not mount', ensureError(error));
            showNotification(i18n.t('contentPreview.errors.actionFailed'), 'error');
        }
    };

    return {
        start,
        dispose,
        isEditing: () => active !== null,
        isBusy: () => active?.editor.draft.busy === true,
        isDirty: () => active?.editor.draft.dirty === true,
        revision: () => revision,
        canSave: () => active?.editor.draft.canSave === true && !active.editor.draft.busy,
        requestSave: async (): Promise<SaveUnitResult> => {
            const session = active;
            if (!session) return { type: 'stop' };
            await session.editor.requestSave();
            if (active === session) return { type: 'stop' };
        }
    };
};

type ContentPreviewImageEditing = ReturnType<typeof createContentPreviewImageEditing>;

export { createContentPreviewImageEditing };
export type { ContentPreviewImageEditing };
