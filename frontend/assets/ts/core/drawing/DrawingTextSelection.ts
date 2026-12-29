/* SoAI - Drawing text selection geometry and input [frontend/assets/ts/core/drawing/DrawingTextSelection.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { insertWithPresence } from '@core/animations/presence/public.ts';
import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { ElementResizeRedrawWatcher } from '@core/layout/elementResizeRedraw.ts';
import { measureViewportBox, measureViewportPoint, toLayoutPixels } from '@core/layout/elementGeometry.ts';
import { DRAWING_TEXT_MAX_LENGTH } from '@core/drawing/DrawingDocument.ts';
import { DRAWING_ACTIONS } from '@core/drawing/editorActions.ts';
import { sourceCoordinatesFromPointer } from '@core/drawing/sourceGeometry.ts';
import { setDrawingControlPresence } from '@core/drawing/editorDom.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { i18n } from '@core/i18n/index.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { createIconSlot } from '@core/ui/icons/view.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import type { DrawingPoint, DrawingText } from '@core/drawing/drawingRecords.ts';
import { DRAWING_TEXT_MAX_SIZE, type DrawingTextExtent } from '@core/drawing/textPainter.ts';

type SelectionHandle = 'move' | 'resize';
type SelectionControl = SelectionHandle | 'delete';
type SelectionGesture = { target: HTMLElement; pointerId: number; origin: DrawingPoint; viewportOrigin: DrawingPoint; text: DrawingText; type: SelectionHandle; moved: boolean };
const DRAG_THRESHOLD = 3;

const keyboardDeltas = new Map<string, DrawingPoint>([
    ['ArrowLeft', { x: -1, y: 0 }],
    ['ArrowRight', { x: 1, y: 0 }],
    ['ArrowUp', { x: 0, y: -1 }],
    ['ArrowDown', { x: 0, y: 1 }]
]);

interface DrawingTextSelectionHost {
    canvas: HTMLCanvasElement;
    layer: HTMLElement;
    viewport: HTMLElement;
    signal: AbortSignal;
    getDraft(): DrawingText | null;
    isCommitted(id: number): boolean;
    measure(text: DrawingText): DrawingTextExtent;
    fontFamily(text: DrawingText): string;
    change(text: DrawingText): void;
}

class DrawingTextSelection {
    readonly #host: DrawingTextSelectionHost;
    readonly #element: HTMLElement;
    readonly #handles: HTMLElement;
    readonly #deleteButton: HTMLButtonElement;
    readonly #editor: HTMLTextAreaElement;
    readonly #redraw = new ElementResizeRedrawWatcher();
    readonly #pointerFrames = new AnimationFrameRenderQueue<PointerEvent>({
        label: 'DrawingTextSelection',
        merge: (_previous, next) => next,
        render: (event) => this.#updateGesture(event)
    });
    #gesture: SelectionGesture | null = null;

    constructor(host: DrawingTextSelectionHost) {
        this.#host = host;
        const element = host.layer.ownerDocument.createElement('div');
        element.className = 'drawing-selection';
        element.dataset['presenceAtomic'] = '';
        element.dataset['presenceVisualOnly'] = '';
        element.hidden = true;
        this.#element = element;
        const handles = host.layer.ownerDocument.createElement('div');
        handles.className = 'drawing-selection__handles';
        this.#handles = handles;
        this.#deleteButton = this.#createHandle('delete');
        handles.append(this.#createHandle('move'), this.#deleteButton, this.#createHandle('resize'));
        const editor = element.ownerDocument.createElement('textarea');
        editor.className = 'drawing-selection__editor';
        editor.hidden = true;
        editor.tabIndex = -1;
        editor.maxLength = DRAWING_TEXT_MAX_LENGTH;
        editor.setAttribute('aria-label', i18n.t('drawing.text'));
        this.#editor = editor;
        element.append(editor, handles);
        insertWithPresence(host.layer, element, null, false);
        const pointer = (event: Event): void => {
            if (event instanceof PointerEvent) this.#continueGesture(event);
        };
        bindEventGroup(
            [
                ...['pointermove', 'pointerup', 'pointercancel', 'lostpointercapture'].map((type) => ({ target: host.layer, type, listener: pointer })),
                {
                    target: editor,
                    type: 'blur',
                    listener: () => {
                        editor.hidden = true;
                    }
                }
            ],
            host.signal
        );
        this.#redraw.observe(host.viewport, () => {
            const text = host.getDraft();
            if (text) this.#projectHandles(text, host.measure(text));
        });
    }

    project(text: DrawingText | null): void {
        setDrawingControlPresence(this.#element, text !== null);
        if (text === null) return;
        this.#element.toggleAttribute('data-placeholder', !text.value.trim());
        this.#deleteButton.hidden = !text.value.trim() && !this.#host.isCommitted(text.id);
        if (this.#editor.value !== text.value) this.#editor.value = text.value;
        this.#editor.style.setProperty('--font-family-selected', this.#host.fontFamily(text));
        const { canvas } = this.#host;
        const extent = this.#host.measure(text);
        this.#projectHandles(text, extent);
        this.#element.style.setProperty('--drawing-selection-x', `${(text.x / canvas.width) * 100}%`);
        this.#element.style.setProperty('--drawing-selection-y', `${(text.y / canvas.height) * 100}%`);
        this.#element.style.setProperty('--drawing-selection-width', `${(Math.min(extent.width, canvas.width - text.x) / canvas.width) * 100}%`);
        this.#element.style.setProperty('--drawing-selection-height', `${(Math.min(extent.height, canvas.height - text.y) / canvas.height) * 100}%`);
    }

    isDragging(): boolean {
        return this.#gesture !== null;
    }

    isEditor(target: EventTarget | null): target is HTMLTextAreaElement {
        return target === this.#editor;
    }

    handlesViewportHeight(): number {
        return measureViewportBox(this.#handles).height;
    }

    beginMove(event: PointerEvent): void {
        this.#beginGesture(event, this.#host.canvas, 'move');
    }

    finishInlineEdit(): void {
        this.#editor.blur();
        this.#editor.hidden = true;
    }

    editInlineText(point?: DrawingPoint): void {
        this.#editor.hidden = false;
        const position = point ? this.#editor.ownerDocument.caretPositionFromPoint?.(point.x, point.y) : undefined;
        const caret = position?.offsetNode === this.#editor ? position.offset : this.#editor.value.length;
        this.#editor.focus({ preventScroll: true });
        this.#editor.setSelectionRange(caret, caret);
    }

    cancelGesture(restore: boolean): void {
        const gesture = this.#gesture;
        if (gesture === null) return;
        this.#gesture = null;
        this.#pointerFrames.cancel();
        delete this.#host.layer.dataset['textDragging'];
        if (gesture.target.hasPointerCapture(gesture.pointerId)) gesture.target.releasePointerCapture(gesture.pointerId);
        if (restore && gesture.moved) this.#host.change(gesture.text);
    }

    dispose(): void {
        this.cancelGesture(false);
        this.finishInlineEdit();
        this.#pointerFrames.dispose();
        this.#redraw.disconnect();
        this.#element.remove();
    }

    #projectHandles(text: DrawingText, extent: DrawingTextExtent): void {
        const { canvas, viewport } = this.#host;
        const box = measureViewportBox(canvas);
        const layoutWidth = toLayoutPixels(box.width, canvas);
        const canvasLayoutWidth = canvas.offsetWidth;
        if (layoutWidth <= 0 || box.width <= 0 || canvasLayoutWidth <= 0) return;
        const sourceScale = canvasLayoutWidth / canvas.width;
        this.#editor.style.setProperty('--drawing-inline-font-size', `${text.size * sourceScale}px`);
        this.#editor.style.setProperty('--drawing-inline-line-height', `${extent.lineHeight * sourceScale}px`);
        const viewportScale = box.width / canvasLayoutWidth;
        const handleScale = canvasLayoutWidth / layoutWidth;
        const visible = measureViewportBox(viewport);
        const handlesWidth = this.#handles.offsetWidth * handleScale * viewportScale;
        const handlesHeight = this.#handles.offsetHeight * handleScale * viewportScale;
        const left = box.left + (text.x / canvas.width) * box.width;
        const top = box.top + (text.y / canvas.height) * box.height;
        const right = box.left + (Math.min(text.x + extent.width, canvas.width) / canvas.width) * box.width;
        const bottom = box.top + (Math.min(text.y + extent.height, canvas.height) / canvas.height) * box.height;
        const maximumLeft = Math.max(visible.left, visible.right - handlesWidth);
        const maximumTop = Math.max(visible.top, visible.bottom - handlesHeight);
        let handlesLeft = left;
        let handlesTop = top;
        if (top - handlesHeight >= visible.top) handlesTop = top - handlesHeight;
        else if (bottom <= maximumTop) handlesTop = bottom;
        else if (right <= maximumLeft) handlesLeft = right;
        else if (left - handlesWidth >= visible.left) handlesLeft = left - handlesWidth;
        this.#element.style.setProperty('--drawing-handle-scale', String(handleScale));
        this.#handles.style.setProperty('--drawing-handle-x', `${(clampNumber(handlesLeft, visible.left, maximumLeft) - left) / viewportScale}px`);
        this.#handles.style.setProperty('--drawing-handle-y', `${(clampNumber(handlesTop, visible.top, maximumTop) - top) / viewportScale}px`);
    }

    #createHandle(type: SelectionControl): HTMLButtonElement {
        const documentRef = this.#host.canvas.ownerDocument;
        const button = documentRef.createElement('button');
        const label = type === 'move' ? i18n.t('drawing.moveText') : type === 'resize' ? i18n.t('drawing.resizeText') : i18n.t('common.delete');
        const variant = type === 'move' ? 'dark' : type === 'resize' ? 'neutral' : 'delete';
        button.className = `drawing-selection__handle drawing-selection__handle--${type} ui-round-button ui-round-button--inline ui-round-button--${variant}`;
        button.type = 'button';
        button.setAttribute('aria-label', label);
        setTooltipText(button, label);
        button.append(createIconSlot(documentRef, getIconSync(type === 'move' ? 'move' : type === 'resize' ? 'resize-corner' : 'close', { size: 16 })));
        if (type === 'delete') {
            button.dataset.action = DRAWING_ACTIONS.DELETE_TEXT;
            button.hidden = true;
            return button;
        }
        const pointer = (event: Event): void => {
            if (event instanceof PointerEvent) this.#beginGesture(event, button, type);
        };
        bindEventGroup(
            [
                { target: button, type: 'pointerdown', listener: pointer },
                { target: button, type: 'keydown', listener: (event) => this.#handleKey(event, type) }
            ],
            this.#host.signal
        );
        return button;
    }

    #beginGesture(event: PointerEvent, target: HTMLElement, type: SelectionHandle): void {
        const text = this.#host.getDraft();
        if (!text || this.#gesture || !event.isPrimary || event.button !== 0) return;
        event.preventDefault();
        this.finishInlineEdit();
        if (target instanceof HTMLButtonElement && event.pointerType !== 'touch') target.focus({ preventScroll: true });
        target.setPointerCapture(event.pointerId);
        this.#gesture = { target, pointerId: event.pointerId, origin: sourceCoordinatesFromPointer(this.#host.canvas, event), viewportOrigin: measureViewportPoint(event), text, type, moved: false };
        this.#host.layer.dataset['textDragging'] = type;
    }

    #continueGesture(event: PointerEvent): void {
        const gesture = this.#gesture;
        if (!gesture || gesture.pointerId !== event.pointerId) return;
        if (event.type === 'pointermove') {
            this.#pointerFrames.schedule(event);
        } else if (event.type === 'pointerup') {
            this.#updateGesture(event);
            this.cancelGesture(false);
            if (!gesture.moved && gesture.target === this.#host.canvas) this.editInlineText(measureViewportPoint(event));
        } else {
            this.cancelGesture(true);
        }
    }

    #updateGesture(event: PointerEvent): void {
        const gesture = this.#gesture;
        if (!gesture || event.pointerId !== gesture.pointerId) return;
        if (!gesture.moved) {
            const viewportPoint = measureViewportPoint(event);
            if (toLayoutPixels(Math.hypot(viewportPoint.x - gesture.viewportOrigin.x, viewportPoint.y - gesture.viewportOrigin.y), this.#host.canvas) < DRAG_THRESHOLD) return;
            gesture.moved = true;
        }
        const point = sourceCoordinatesFromPointer(this.#host.canvas, event);
        this.#applyDelta(gesture.text, gesture.type, { x: point.x - gesture.origin.x, y: point.y - gesture.origin.y });
    }

    #handleKey(event: Event, type: SelectionHandle): void {
        if (!(event instanceof KeyboardEvent) || event.altKey || event.metaKey || event.ctrlKey || this.#gesture) return;
        const direction = keyboardDeltas.get(event.key);
        const text = this.#host.getDraft();
        if (!direction || !text) return;
        event.preventDefault();
        const step = event.shiftKey ? 10 : 1;
        this.#applyDelta(text, type, { x: direction.x * step, y: direction.y * step });
    }

    #applyDelta(text: DrawingText, type: SelectionHandle, delta: DrawingPoint): void {
        if (type === 'resize') {
            const distance = Math.abs(delta.x) >= Math.abs(delta.y) ? delta.x : delta.y;
            this.#host.change({ ...text, size: Math.round(clampNumber(text.size + distance, 1, DRAWING_TEXT_MAX_SIZE)) });
        } else {
            const box = measureViewportBox(this.#host.canvas);
            const extent = this.#host.measure(text);
            const { canvas } = this.#host;
            const inset = box.width > 0 ? canvas.width / box.width : 1;
            const limit = (length: number, size: number, start: number): number => Math.max(start, length - (size <= length ? size : inset));
            const maximumX = limit(canvas.width, extent.width, text.x);
            const maximumY = limit(canvas.height, extent.height, text.y);
            this.#host.change({ ...text, x: clampNumber(text.x + delta.x, 0, maximumX), y: clampNumber(text.y + delta.y, 0, maximumY) });
        }
    }
}

export { DrawingTextSelection };
