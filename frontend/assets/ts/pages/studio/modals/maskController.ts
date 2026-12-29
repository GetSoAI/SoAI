/* SoAI - Studio mask editing and transactional save [frontend/assets/ts/pages/studio/modals/maskController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { deferUntilPresenceExitsSettle } from '@core/animations/presence/public.ts';
import { createActionIdSet } from '@core/dom/actions/actionIdGuard.ts';
import { bindTypedResolvedDataActionListener } from '@core/dom/dataActionBinding.ts';
import { DRAWING_ACTIONS } from '@core/drawing/editorActions.ts';
import { DrawingPointerInput } from '@core/drawing/DrawingPointerInput.ts';
import type { DrawingInkOperation } from '@core/drawing/drawingCatalog.ts';
import { fitsDrawingSurface } from '@core/drawing/sourceGeometry.ts';
import { createAbortSignalScope, isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { encodeCanvasImage } from '@core/media/canvasImageEncoding.ts';
import { attachBeforeCloseConfirmationGuard } from '@core/modals/closeGuard.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { generateSecureId } from '@core/primitives/idGenerator.ts';
import { showUnsavedChangesConfirmation } from '@core/modals/unsavedChangesConfirmation.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import { requireModalPresenter } from '@core/modals/modalPresenter.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioImageSource, StudioMask } from '@pages/studio/contracts/sessionDomain.ts';
import type { MaskArea, MaskOperation, StudioImageIntakeCapture } from '@pages/studio/contracts/imageInputDomain.ts';
import { encodeMaskAlpha, MaskDrawing, paintMaskOperation, readMaskPng, STUDIO_MASK_LIMITS } from '@pages/studio/modals/maskDrawingDomain.ts';
import { mountMaskViewport } from '@pages/studio/modals/maskViewportDomain.ts';
import { MASK_ACTIONS, STUDIO_MASK_MODAL } from '@pages/studio/modals/maskModal.ts';
import { studioIntakeWarning } from '@pages/studio/services/draftMediaDomain.ts';
import { requireStudioChild } from '@pages/studio/dom.ts';

const { SELECT_TOOL, UNDO, REDO, CLEAR, SAVE } = DRAWING_ACTIONS;
const { guard: isMaskAction } = createActionIdSet(SELECT_TOOL, UNDO, REDO, CLEAR, SAVE, ...Object.values(MASK_ACTIONS));

interface StudioMaskEditorOptions {
    readonly reference: StudioImageSource;
    readonly mask: StudioMask | null;
    isCurrent(): boolean;
    openAttachment(capture: StudioImageIntakeCapture): void;
    upload(file: File, signal: AbortSignal): Promise<string>;
    apply(mask: StudioMask | null): void;
}

const createMaskEditorDraftGuard =
    (signal: AbortSignal, isCurrent: () => boolean, onStale: () => void): (() => boolean) =>
    () => {
        if (signal.aborted) return false;
        if (isCurrent()) return true;
        onStale();
        return false;
    };

const openStudioMaskEditor = (host: Pick<StudioPageHost, 'documentRef' | 'feedback' | 'owner' | 'run' | 'signal' | 'confirm'>, options: StudioMaskEditorOptions): void => {
    const { reference, mask } = options;
    if (!fitsDrawingSurface(reference.width, reference.height, STUDIO_MASK_LIMITS)) {
        host.feedback.warning(i18n.t('drawing.tooLarge'));
        return;
    }
    const presenter = requireModalPresenter();
    if (presenter.isOpen(STUDIO_MASK_MODAL)) return;
    const modal = presenter.requireElement(STUDIO_MASK_MODAL);
    const canvas = requireStudioChild(modal, '.studio-mask-canvas', HTMLCanvasElement);
    const image = requireStudioChild(modal, '.studio-mask-image', HTMLImageElement);
    const size = requireStudioChild(modal, '.studio-mask-size input', HTMLInputElement);
    const viewport = requireStudioChild(modal, '.studio-mask-viewport', HTMLElement);
    const layer = requireStudioChild(viewport, '.studio-mask-layer', HTMLElement);
    const areaField = (field: string): HTMLInputElement => requireStudioChild(modal, `[data-mask-area="${field}"]`, HTMLInputElement);
    const areaX = areaField('x');
    const areaY = areaField('y');
    const areaWidth = areaField('width');
    const areaHeight = areaField('height');
    const areaInputs = [areaX, areaY, areaWidth, areaHeight];
    const status = requireStudioChild(modal, '.studio-mask-status', HTMLElement);
    const control = (token: string): HTMLButtonElement => requireStudioChild(modal, modalUiSelector(STUDIO_MASK_MODAL, token), HTMLButtonElement);
    const context = canvas.getContext('2d', { willReadFrequently: true });
    if (context === null) throw new Error('Studio mask needs a canvas context');
    const drawing = new MaskDrawing(mask?.operations ?? []);
    const initialOperations = drawing.visibleOperations();
    canvas.width = reference.width;
    canvas.height = reference.height;
    image.width = reference.width;
    image.height = reference.height;
    image.src = reference.src;
    areaX.max = String(reference.width - 1);
    areaY.max = String(reference.height - 1);
    areaX.value = '0';
    areaY.value = '0';
    areaWidth.value = String(reference.width);
    areaHeight.value = String(reference.height);
    status.textContent = '';
    size.value = size.defaultValue;
    let tool: 'brush' | 'eraser' | 'pan' = 'brush';
    let visible = true;

    let dirty = false;
    let saving = false;
    const color = (): string => getComputedStyle(canvas).getPropertyValue('--studio-mask-paint').trim();
    const syncMaskVisibility = (): void => {
        const visibility = control('toggle');
        const visibilityLabel = visible ? i18n.t('studio.mask.hide') : i18n.t('studio.mask.show');
        visibility.setAttribute('aria-pressed', String(visible));
        visibility.setAttribute('aria-label', visibilityLabel);
        setTooltipText(visibility, visibilityLabel);
    };
    const update = (preview: DrawingInkOperation | null = null): void => {
        context.clearRect(0, 0, canvas.width, canvas.height);
        const operations = drawing.visibleOperations();
        dirty = operations.length !== initialOperations.length || operations.some((operation, index) => operation !== initialOperations[index]);
        const paint = color();
        for (const operation of operations) paintMaskOperation(context, operation, paint);
        if (preview?.type === 'stroke') paintMaskOperation(context, preview, paint);
        if (preview === null && !saving) {
            const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
            let count = 0;
            for (let alpha = 3; alpha < pixels.length; alpha += 4) if ((pixels[alpha] ?? 0) >= 128) count += 1;
            const selected = (100 * count) / (canvas.width * canvas.height);
            status.textContent = i18n.t('studio.references.maskChip', { percent: i18n.formatNumber(selected, { maximumFractionDigits: 1 }) });
        }
        canvas.dataset['maskVisible'] = String(visible);
        viewport.dataset['panning'] = String(tool === 'pan');
        syncMaskVisibility();
        setControlDisabledState(control('undo'), saving || preview !== null || !drawing.canUndo());
        setControlDisabledState(control('redo'), saving || preview !== null || !drawing.canRedo());
        setControlDisabledState(control('clear'), saving || preview !== null || !drawing.hasSelectionOperations());
        setControlDisabledState(control('save'), saving || preview !== null || !dirty);
        control('tool-brush').setAttribute('aria-pressed', String(tool === 'brush'));
        control('pan').setAttribute('aria-pressed', String(tool === 'pan'));
        control('tool-eraser').setAttribute('aria-pressed', String(tool === 'eraser'));
        pointer.refreshHover();
    };
    const ownership = presenter.acquireOwnership(STUDIO_MASK_MODAL, host.owner);
    const scope = createAbortSignalScope([ownership.signal, host.signal()]);
    const { signal } = scope;
    const canApply = createMaskEditorDraftGuard(signal, options.isCurrent, () => {
        host.feedback.info(i18n.t('studio.references.errorMaskMissing'));
        presenter.close(STUDIO_MASK_MODAL, { force: true });
    });
    const save = async (): Promise<void> => {
        if (!dirty) return;
        saving = true;
        update();
        status.textContent = i18n.t('studio.blocking.maskUploading');
        try {
            const pixels = context.getImageData(0, 0, canvas.width, canvas.height);
            const selected = encodeMaskAlpha(pixels.data);
            let next: StudioMask | null = null;
            if (selected > 0) {
                const encoded = host.documentRef.createElement('canvas');
                encoded.width = canvas.width;
                encoded.height = canvas.height;
                const encodedContext = encoded.getContext('2d');
                if (encodedContext === null) throw new Error('Studio mask export needs a canvas context');
                encodedContext.putImageData(pixels, 0, 0);
                const [blob, preview] = await Promise.all([encodeCanvasImage(encoded, 'image/png'), encodeCanvasImage(canvas, 'image/png')]);
                if (!canApply()) return;
                const file = new File([blob], `${generateSecureId('mask')}.png`, { type: 'image/png' });
                const path = await options.upload(file, signal);
                if (!canApply()) return;
                next = { overlay: URL.createObjectURL(preview), operations: drawing.visibleOperations(), percent: (100 * selected) / (canvas.width * canvas.height), path, upload: 'ready', blob };
            }
            options.apply(next);
            dirty = false;
            presenter.close(STUDIO_MASK_MODAL, { force: true });
        } catch (error) {
            if (signal.aborted || isAbortError(error)) return;
            status.textContent = i18n.t('studio.blocking.maskFailed');
            host.feedback.handle(ensureError(error), 'StudioMaskSave');
        } finally {
            saving = false;
            if (!signal.aborted) {
                const message = status.textContent;
                update();
                if (message !== null) status.textContent = message;
            }
        }
    };
    const commit = (operation: MaskOperation): boolean => {
        const applied = drawing.commit(operation);
        if (applied) visible = true;
        update();
        if (!applied) status.textContent = i18n.t('chat.sketch.capacityReached');
        return applied;
    };
    const readArea = (): MaskArea | null => {
        areaWidth.max = String(reference.width - areaX.valueAsNumber);
        areaHeight.max = String(reference.height - areaY.valueAsNumber);
        if (areaInputs.some((field) => !field.reportValidity())) return null;
        return { x: areaX.valueAsNumber, y: areaY.valueAsNumber, width: areaWidth.valueAsNumber, height: areaHeight.valueAsNumber };
    };
    const attach = (): void => {
        options.openAttachment((attachmentSignal, reportWarning) => {
            const isCurrent = (): boolean => !attachmentSignal.aborted && canApply() && !saving;
            return {
                types: ['image/png'],
                capacity: 1,
                isCurrent,
                acquire: async (files, workspace, isSelectionCurrent) => {
                    const [file] = files;
                    if (file === undefined || files.length !== 1 || !isCurrent()) return false;
                    try {
                        const raster = await readMaskPng(host.documentRef, file, reference.width, reference.height, color());
                        if (!isCurrent() || isSelectionCurrent?.() === false) return false;
                        if (raster !== null) {
                            const applied = commit({ type: 'raster', image: raster });
                            const warning = studioIntakeWarning(0, 0, workspace?.overflow ?? 0, 'references', 1);
                            if (applied && warning !== '') host.feedback.warning(warning);
                            return applied;
                        }
                    } catch (error) {
                        if (!isCurrent() || isAbortError(error)) return false;
                        if (!(error instanceof DOMException && error.name === 'InvalidStateError')) throw ensureError(error);
                    }
                    reportWarning(i18n.t('studio.mask.invalidFile'));
                    return false;
                }
            };
        });
    };
    const canDraw = (): boolean => !saving && tool !== 'pan' && !navigation.isNavigating();
    const pointer = new DrawingPointerInput({
        canvas,
        layer,
        viewport,
        signal,
        useDisplayStrokeWidth: true,
        canStart: () => canDraw() && canApply(),
        canHover: () => canDraw() && !modal.inert && options.isCurrent(),
        resolveBrush: () => ({ tool: tool === 'eraser' ? tool : 'brush', width: size.valueAsNumber }),
        resolveColor: color,
        capacity: (points) => drawing.capacity(points),
        onCapacityRejected: () => (status.textContent = i18n.t('chat.sketch.capacityReached')),
        onPreview: update,
        onCommit: (operation) => {
            if (operation.type === 'stroke') commit(operation);
        },
        onCancel: () => update()
    });
    const navigation = mountMaskViewport(
        viewport,
        layer,
        signal,
        () => tool === 'pan',
        () => pointer.cancelGesture(),
        () => pointer.refreshHover()
    );
    size.addEventListener('input', () => pointer.refreshHover(), { signal });
    bindTypedResolvedDataActionListener({
        root: modal,
        signal,
        eventType: 'click',
        isAction: isMaskAction,
        onAction: ({ action, actionElement }) => {
            if (saving || !canApply() || pointer.isDrawing() || navigation.isNavigating()) return;
            switch (action) {
                case SAVE:
                    host.run('StudioMaskSave', save);
                    return;
                case MASK_ACTIONS.upload:
                    attach();
                    return;
                case MASK_ACTIONS.zoomIn:
                    navigation.zoomIn();
                    return;
                case MASK_ACTIONS.zoomOut:
                    navigation.zoomOut();
                    return;
                case MASK_ACTIONS.fit:
                    navigation.fit();
                    return;
                case MASK_ACTIONS.toggle:
                    visible = !visible;
                    break;
                case MASK_ACTIONS.pan:
                    tool = 'pan';
                    break;
                case SELECT_TOOL: {
                    const selectedTool = actionElement.dataset['sketchTool'];
                    if (selectedTool === 'brush' || selectedTool === 'eraser') tool = selectedTool;
                    break;
                }
                case UNDO:
                    drawing.undo();
                    break;
                case REDO:
                    drawing.redo();
                    break;
                case MASK_ACTIONS.addArea:
                case MASK_ACTIONS.removeArea: {
                    const area = readArea();
                    if (area !== null) commit({ type: 'area', area, remove: action === MASK_ACTIONS.removeArea });
                    return;
                }
                case MASK_ACTIONS.invert:
                    commit({ type: 'invert' });
                    return;
                case CLEAR:
                    host.run('StudioMaskClear', async () => {
                        const title = i18n.t('studio.mask.clearTitle');
                        const confirmText = i18n.t('chat.sketch.clear');
                        if ((await host.confirm({ title, message: i18n.t('studio.mask.clearConfirm'), confirmText, variant: 'warning' })) && canApply()) commit({ type: 'clear' });
                    });
                    return;
            }
            update();
        }
    });
    const detachGuard = attachBeforeCloseConfirmationGuard({
        modal,
        presenter,
        modalId: STUDIO_MASK_MODAL,
        shouldConfirmClose: () => dirty,
        confirmClose: () => showUnsavedChangesConfirmation({ owner: host.owner, message: i18n.t('chat.sketch.discardConfirm'), confirmText: i18n.t('common.discard') })
    });
    signal.addEventListener(
        'abort',
        () => {
            detachGuard();
            pointer.dispose();
            const clear = (): void => {
                const current = presenter.getOwnership(STUDIO_MASK_MODAL);
                if (current !== null && current !== ownership) return;
                image.removeAttribute('src');
                canvas.width = 0;
                canvas.height = 0;
            };
            if (!deferUntilPresenceExitsSettle(modal, clear)) clear();
            scope.cleanup();
        },
        { once: true }
    );
    modal.addEventListener('core.modal.localize', syncMaskVisibility, { signal });
    modal.addEventListener('core.modal.close', () => presenter.releaseOwnership(ownership), { signal, once: true });
    update();
    try {
        presenter.open(STUDIO_MASK_MODAL, { owner: host.owner }, ownership);
    } catch (error) {
        presenter.releaseOwnership(ownership);
        throw error;
    }
};

export { createMaskEditorDraftGuard, openStudioMaskEditor };
