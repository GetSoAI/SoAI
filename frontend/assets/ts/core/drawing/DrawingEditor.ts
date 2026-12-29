/* SoAI - Shared drawing editor session and host integration [frontend/assets/ts/core/drawing/DrawingEditor.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveDelegatedActionElement } from '@core/dom/dataAction.ts';
import { isEditableKeyboardTarget } from '@core/dom/editableTargets.ts';
import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { isAbortError, throwIfAborted } from '@core/errors/abort.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { createBusyDisabledToken, setBusyDisabledState, type BusyDisabledToken } from '@core/ui/controls/busyDisabledState.ts';
import { DrawingCanvas } from '@core/drawing/DrawingCanvas.ts';
import { DrawingDocument } from '@core/drawing/DrawingDocument.ts';
import { DrawingPointerInput } from '@core/drawing/DrawingPointerInput.ts';
import { DrawingTextEditing } from '@core/drawing/DrawingTextEditing.ts';
import { DRAWING_ACTIONS, isDrawingAction } from '@core/drawing/editorActions.ts';
import { DRAWING_DEFAULT_COLOR, DRAWING_DEFAULT_TOOL, DRAWING_SIZE_MIN, DRAWING_TOOLS, findDrawingTool, normalizeDrawingColor, type DrawingFreehandToolType, type DrawingShapeType, type DrawingToolType } from '@core/drawing/drawingCatalog.ts';
import type { DrawingMutationResult } from '@core/drawing/drawingRecords.ts';
import type { DrawingDraftState, DrawingEditorHost, DrawingEditorMount } from '@core/drawing/editorContracts.ts';
import { projectDrawingHistory, projectDrawingStyle, resolveDrawingControls, setDrawingControlPresence, type DrawingControls } from '@core/drawing/editorDom.ts';

class DrawingEditor {
    readonly #mount: DrawingEditorMount;
    readonly #host: DrawingEditorHost;
    readonly #controls: DrawingControls;
    readonly #history: DrawingDocument<DrawingFreehandToolType, DrawingShapeType>;
    readonly #canvas: DrawingCanvas;
    readonly #pointer: DrawingPointerInput;
    readonly #text: DrawingTextEditing;
    readonly #lifetime = new AbortController();
    readonly #sizes = new Map<DrawingToolType, number>(DRAWING_TOOLS.map((tool) => [tool.type, tool.defaultSize]));
    #tool: DrawingToolType = DRAWING_DEFAULT_TOOL;
    #color = DRAWING_DEFAULT_COLOR;
    #pan = false;
    #busy: BusyDisabledToken | null = null;

    constructor(mount: DrawingEditorMount, host: DrawingEditorHost) {
        throwIfAborted(host.signal);
        this.#mount = mount;
        this.#host = host;
        this.#controls = resolveDrawingControls(mount.root, mount.id);
        this.#history = new DrawingDocument(host.historyLimits);
        this.#canvas = new DrawingCanvas(mount.canvas, host.surface, host.surfaceLimits, this.#onBrushFailure);
        this.#text = new DrawingTextEditing({
            mount,
            controls: this.#controls,
            projection: this.#canvas,
            history: this.#history,
            signal: this.#lifetime.signal,
            canInteract: () => this.#canInteract(),
            onChange: () => this.#project(),
            onCapacityRejected: () => this.#showCapacity()
        });
        const canDraw = (): boolean => this.#canInteract() && !this.#text.active && !this.#pan;
        this.#pointer = new DrawingPointerInput({
            canvas: mount.canvas,
            layer: mount.layer,
            viewport: mount.viewport,
            signal: this.#lifetime.signal,
            useDisplayStrokeWidth: host.useDisplayStrokeWidth === true,
            canStart: canDraw,
            canHover: canDraw,
            resolveBrush: () => ({ tool: this.#tool, width: this.#sizes.get(this.#tool) ?? DRAWING_SIZE_MIN }),
            resolveColor: () => this.#color,
            onPreview: (operation) => this.#canvas.preview(operation),
            capacity: (points, type) => this.#history.capacity(points, type),
            onCapacityRejected: () => this.#showCapacity(),
            onCommit: (operation) => {
                if (!this.#canvas.stage(operation)) return;
                const result = this.#history.commit(operation);
                if (result.type === 'applied') {
                    this.#canvas.commit(operation, this.#history.visibleLayer());
                } else this.#canvas.preview(null);
                this.#reflect(result);
            },
            onCancel: () => this.#canvas.preview(null)
        });
        this.#bind();
        this.#canvas.setScene(this.#history.visibleLayer());
        this.#project();
    }

    get draft(): DrawingDraftState {
        const hasContent = this.#history.hasContent();
        return { dirty: hasContent || this.#text.hasChanges(), canSave: this.#text.canSave(hasContent), editingText: this.#text.active, busy: this.#busy !== null };
    }

    isInteractionIdle(): boolean {
        return this.#canInteract() && !this.#pointer.isDrawing() && !this.#text.active;
    }

    cancelTouchStroke(pointerId: number): void {
        this.#pointer.cancelTouchGesture(pointerId);
    }

    resize(width: number, height: number): void {
        this.#canvas.resize(width, height, this.#history.visibleLayer());
        this.#pointer.refreshHover();
    }

    focus(): void {
        this.#controls.pen.focus({ preventScroll: true });
    }

    dispose(): void {
        if (this.#lifetime.signal.aborted) return;
        this.#lifetime.abort();
        this.#pointer.dispose();
        this.#text.dispose();
        this.#canvas.dispose();
        if (this.#text.active) this.#projectMode(false);
        this.#releaseSave();
        this.#host.onPanChange?.(false);
    }

    #bind(): void {
        const { root } = this.#mount;
        bindEventGroup(
            [
                { target: this.#host.signal, type: 'abort', listener: () => this.dispose(), options: { once: true } },
                { target: root, type: 'click', listener: (event) => this.#handleClick(event) },
                { target: root.ownerDocument, type: 'keydown', listener: (event) => this.#handleKey(event) },
                { target: root, type: 'input', listener: (event) => this.#handleInput(event) }
            ],
            this.#lifetime.signal
        );
    }

    #handleInput(event: Event): void {
        if (!this.#canInteract() || this.#text.active) return;
        const controls = this.#controls;
        if (event.target === controls.color) this.#selectColor(controls.color.value);
        if (event.target === controls.size) {
            this.#sizes.set(this.#tool, controls.size.valueAsNumber);
            this.#project();
        }
    }

    #handleClick(event: Event): void {
        const element = resolveDelegatedActionElement({ event, root: this.#mount.root, ignoreDisabled: true, preventDefault: 'never' });
        if (!element || !isDrawingAction(element.dataset.action)) return;
        event.preventDefault();
        event.stopPropagation();
        if (!this.#canInteract() || this.#pointer.isDrawing()) return;
        const action = element.dataset.action;
        if (action === DRAWING_ACTIONS.SAVE) {
            terminateHandledPromise(this.requestSave());
            return;
        }
        if (this.#text.active) {
            if (action === DRAWING_ACTIONS.CANCEL) this.#finishText();
            if (action === DRAWING_ACTIONS.DONE && this.#text.commit()) this.#finishText();
            if (action === DRAWING_ACTIONS.ADD_TEXT) this.#text.add();
            if (action === DRAWING_ACTIONS.DELETE_TEXT) this.#text.delete();
            return;
        }
        if (action === DRAWING_ACTIONS.TEXT) {
            this.#host.onPanChange?.(false);
            this.#projectMode(true);
            this.#text.open(this.#color);
        }
        if (action === DRAWING_ACTIONS.PAN && this.#host.panAvailable) this.#selectPan(true);
        if (action === DRAWING_ACTIONS.SELECT_TOOL) {
            const tool = findDrawingTool(element.dataset['sketchTool']);
            if (tool === null) throw new Error('Unrecognized drawing tool');
            this.#tool = tool.type;
            this.#selectPan(false);
        }
        if (action === DRAWING_ACTIONS.SELECT_COLOR) this.#selectColor(element.dataset['sketchColor']);
        if (action === DRAWING_ACTIONS.CLEAR) this.#rebuild(this.#history.clear());
        if (action === DRAWING_ACTIONS.UNDO) this.#rebuild(this.#history.undo());
        if (action === DRAWING_ACTIONS.REDO) this.#rebuild(this.#history.redo());
    }

    #handleKey(event: Event): void {
        const { root } = this.#mount;
        if (!(event instanceof KeyboardEvent) || event.defaultPrevented || event.isComposing || event.altKey || !(event.ctrlKey || event.metaKey) || !this.isInteractionIdle() || isEditableKeyboardTarget(event.target)) return;
        if (!(event.target instanceof Node) || (!root.contains(event.target) && event.target !== root.ownerDocument.body) || root.inert) return;
        const key = event.key.toLowerCase();
        if (key !== 'y' && key !== 'z') return;
        event.preventDefault();
        this.#rebuild(key === 'y' || event.shiftKey ? this.#history.redo() : this.#history.undo());
    }

    #selectColor(value: string | undefined): void {
        const color = normalizeDrawingColor(value);
        if (color === null) return;
        this.#color = color;
        this.#project();
    }

    #selectPan(pan: boolean): void {
        this.#pan = pan;
        this.#host.onPanChange?.(pan);
        this.#project();
    }

    #canInteract(): boolean {
        return !this.#lifetime.signal.aborted && !this.#mount.root.inert && this.#busy === null && this.#host.canInteract();
    }

    readonly #onBrushFailure = (error: Error): void => {
        this.#pointer.cancelGesture();
        errorHandler.error('DrawingEditor', 'Color brush projection failed', error);
        this.#controls.status.textContent = i18n.t('common.notifications.actionFailed');
        this.#controls.status.hidden = false;
    };

    #showCapacity(): void {
        this.#controls.status.textContent = i18n.t('chat.sketch.capacityReached');
        this.#controls.status.hidden = false;
    }

    #reflect(result: DrawingMutationResult): void {
        if (result.type === 'applied') this.#controls.status.hidden = true;
        if (result.type === 'capacity-rejected') this.#showCapacity();
        this.#project();
    }

    #rebuild(result: DrawingMutationResult): void {
        if (result.type === 'applied') this.#canvas.setScene(this.#history.visibleLayer());
        this.#reflect(result);
    }

    #project(): void {
        const controls = this.#controls;
        const size = this.#sizes.get(this.#tool) ?? DRAWING_SIZE_MIN;
        const draft = this.draft;
        projectDrawingStyle(controls, this.#mount.canvas, this.#tool, this.#color, size, this.#pan, draft.editingText);
        projectDrawingHistory(controls, this.#mount.saveButton, this.#history, draft);
        this.#pointer.refreshHover();
        this.#host.onDraftChange(draft);
    }

    #projectMode(text: boolean): void {
        const controls = this.#controls;
        setDrawingControlPresence(controls.toolsPanel, !text);
        setDrawingControlPresence(controls.textPanel, text);
        if (this.#mount.resizeHandle) setDrawingControlPresence(this.#mount.resizeHandle, !text);
    }

    #finishText(): void {
        this.#text.close();
        this.#projectMode(false);
        this.#selectPan(this.#pan);
        this.#controls.textTool.focus({ preventScroll: true });
    }

    async requestSave(): Promise<void> {
        if (!this.#canInteract() || this.#pointer.isDrawing() || !this.draft.canSave) return;
        if (this.#text.active) {
            if (!this.#text.commit()) return;
            this.#finishText();
        }
        this.#busy = setBusyDisabledState(this.#mount.saveButton, { isBusy: true, createToken: createBusyDisabledToken });
        this.#project();

        const signal = this.#lifetime.signal;
        try {
            const blob = await this.#canvas.exportPng(signal);
            throwIfAborted(signal);
            await this.#host.save(blob, signal);
        } catch (error) {
            if (!signal.aborted && !isAbortError(error)) this.#host.onSaveError(ensureError(error));
        } finally {
            if (!signal.aborted) {
                this.#releaseSave();
                this.#project();
                const { root, saveButton } = this.#mount;
                if (saveButton.isConnected && isAvailableFocusTarget(saveButton) && !root.contains(root.ownerDocument.activeElement)) saveButton.focus({ preventScroll: true });
            }
        }
    }

    #releaseSave(): void {
        if (this.#busy === null) return;
        setBusyDisabledState(this.#mount.saveButton, { isBusy: false, token: this.#busy });
        this.#busy = null;
    }
}

export { DrawingEditor };
