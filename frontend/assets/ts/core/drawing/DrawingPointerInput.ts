/* SoAI - Source-pixel drawing pointer input [frontend/assets/ts/core/drawing/DrawingPointerInput.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { ElementResizeRedrawWatcher } from '@core/layout/elementResizeRedraw.ts';
import { measureElementLayoutDimensions, measureViewportBox, measureViewportPoint, type GeometryBox } from '@core/layout/elementGeometry.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { sourceCoordinatesFromPointer, sourcePointFromPointer } from '@core/drawing/sourceGeometry.ts';
import { DRAWING_HIGHLIGHTER_TIP, isDrawingShapeType, type DrawingInkOperation, type DrawingSurfacePoint } from '@core/drawing/drawingCatalog.ts';
import type { DrawingPointerInputHost, DrawingStyle } from '@core/drawing/editorContracts.ts';

type ActiveGesture = {
    pointerId: number;
    pointerType: string;
    style: DrawingStyle;
    points: DrawingSurfacePoint[];
};

const MIN_SHAPE_EXTENT = 1;
const MIN_SOLO_RING_DIAMETER = 4;

class DrawingPointerInput {
    readonly #host: DrawingPointerInputHost;
    readonly #overlay: HTMLElement;
    readonly #ring: HTMLElement;
    readonly #redraw: ElementResizeRedrawWatcher;
    readonly #hoverFrames = new AnimationFrameRenderQueue<boolean>({ label: 'DrawingBrushPreview', merge: (_previous, next) => next, render: (recheckTarget) => this.#renderHover(recheckTarget) });
    #gesture: ActiveGesture | null = null;
    #hoverPointer: PointerEvent | null = null;
    #ringGeometry = { inlineSize: 0, blockSize: 0, scale: 0 };

    constructor(host: DrawingPointerInputHost) {
        this.#host = host;
        const documentRef = host.canvas.ownerDocument;
        this.#overlay = documentRef.createElement('div');
        this.#overlay.className = 'drawing-brush-preview';
        this.#overlay.setAttribute('aria-hidden', 'true');
        this.#overlay.hidden = true;
        this.#ring = documentRef.createElement('div');
        this.#ring.className = 'drawing-brush-preview__ring';
        this.#overlay.append(this.#ring);
        this.#redraw = new ElementResizeRedrawWatcher({ measureDimensions: measureViewportBox, resolveViewport: () => host.viewport });
        this.#redraw.observe(host.canvas, this.refreshHover);
        const listener = (event: Event): void => {
            if (event instanceof PointerEvent) this.#handlePointer(event);
        };
        const view = documentRef.defaultView;
        bindEventGroup(
            [
                ...['pointerenter', 'pointerleave', 'pointerdown', 'pointermove', 'pointerup', 'pointercancel', 'lostpointercapture'].map((type) => ({ target: host.canvas, type, listener })),
                { target: documentRef, type: 'scroll', listener: this.refreshHover, options: { capture: true, passive: true } },
                { target: documentRef, type: 'fullscreenchange', listener: this.refreshHover },
                { target: documentRef, type: 'core.modal.open', listener: this.refreshHover },
                { target: documentRef, type: 'visibilitychange', listener: () => this.#clearHover() },
                ...(view
                    ? [
                          { target: view, type: INTERFACE_SCALE_CHANGED_EVENT, listener: this.refreshHover },
                          { target: view, type: 'blur', listener: () => this.#clearHover() }
                      ]
                    : [])
            ],
            host.signal
        );
        host.layer.append(this.#overlay);
    }

    isDrawing(): boolean {
        return this.#gesture !== null;
    }

    dispose(): void {
        this.#clearHover();
        this.#hoverFrames.dispose();
        this.#redraw.disconnect();
        this.#overlay.remove();
        this.cancelGesture();
    }

    cancelGesture(): void {
        this.#clearHover();
        const gesture = this.#gesture;
        if (gesture === null) return;
        this.#gesture = null;
        this.#release(gesture);
        this.#host.onCancel();
    }

    cancelTouchGesture(pointerId: number): void {
        if (this.#gesture?.pointerId === pointerId && this.#gesture.pointerType === 'touch') this.cancelGesture();
    }

    readonly refreshHover = (): void => {
        if (!this.#hoverPointer) return;
        if (this.#host.canHover()) this.#hoverFrames.schedule(true);
        else this.#clearHover();
    };

    #sourceWidth(width: number, box: GeometryBox): number {
        return this.#host.useDisplayStrokeWidth && box.width > 0 ? width * (this.#host.canvas.width / box.width) : width;
    }

    #hideRing(): void {
        if (this.#overlay.hidden) return;
        this.#overlay.hidden = true;
        this.#host.canvas.removeAttribute('data-drawing-brush-preview');
    }

    #clearHover(): void {
        this.#hoverPointer = null;
        this.#hoverFrames.cancel();
        this.#hideRing();
    }

    #trackHover(event: PointerEvent): void {
        if (!event.isPrimary || event.buttons !== 0 || (event.pointerType !== 'mouse' && (event.pointerType !== 'pen' || event.pressure !== 0))) return;
        this.#hoverPointer = event;
        this.#hoverFrames.schedule(event.type === 'pointerup');
    }

    #renderHover(recheckTarget: boolean): void {
        const event = this.#hoverPointer;
        const { canvas } = this.#host;
        if (!event || this.#gesture || !this.#host.canHover() || this.#host.signal.aborted) return this.#hideRing();
        const brush = this.#host.resolveBrush();
        if (isDrawingShapeType(brush.tool)) return this.#hideRing();
        if (recheckTarget) {
            const point = measureViewportPoint(event);
            if (canvas.ownerDocument.elementFromPoint(point.x, point.y) !== canvas) return this.#clearHover();
        }
        const box = measureViewportBox(canvas);
        const { width, height } = canvas;
        const { width: layoutWidth } = measureElementLayoutDimensions(canvas);
        if (box.width <= 0 || box.height <= 0 || width <= 0 || height <= 0 || layoutWidth <= 0 || !Number.isFinite(brush.width) || brush.width <= 0) return this.#hideRing();
        const source = sourceCoordinatesFromPointer(canvas, event, box);
        if (source.x < 0 || source.y < 0 || source.x >= width || source.y >= height) return this.#clearHover();
        const sourceWidth = this.#sourceWidth(brush.width, box);
        const chisel = brush.tool === 'highlighter';
        const inlineSize = sourceWidth / width;
        const blockSize = (sourceWidth * (chisel ? DRAWING_HIGHLIGHTER_TIP.aspectRatio : 1)) / height;
        const scale = box.width / layoutWidth;
        const previous = this.#ringGeometry;
        if (inlineSize !== previous.inlineSize || blockSize !== previous.blockSize || scale !== previous.scale) {
            this.#ring.style.inlineSize = `${inlineSize * 100}%`;
            this.#ring.style.blockSize = `${blockSize * 100}%`;
            this.#ring.style.setProperty('--drawing-brush-scale', String(scale));
            this.#ringGeometry = { inlineSize, blockSize, scale };
        }
        this.#ring.style.transform = `translate3d(${(source.x / width) * 100}cqw, ${(source.y / height) * 100}cqh, 0) translate(-50%, -50%)${chisel ? ` rotate(${DRAWING_HIGHLIGHTER_TIP.angle}rad)` : ''}`;
        if (this.#overlay.hidden) this.#overlay.hidden = false;
        canvas.toggleAttribute('data-drawing-brush-preview', inlineSize * box.width >= MIN_SOLO_RING_DIAMETER && blockSize * box.height >= MIN_SOLO_RING_DIAMETER);
    }

    #release(gesture: ActiveGesture): void {
        if (this.#host.canvas.hasPointerCapture(gesture.pointerId)) this.#host.canvas.releasePointerCapture(gesture.pointerId);
    }

    #reject(gesture: ActiveGesture): void {
        this.#gesture = null;
        this.#release(gesture);
        this.#host.onCancel();
        this.#host.onCapacityRejected();
    }

    #handlePointer(event: PointerEvent): void {
        if (event.type === 'pointerdown') {
            this.#clearHover();
            this.#begin(event);
            return;
        }
        if (event.type === 'pointerleave' || event.type === 'pointercancel') {
            if (this.#hoverPointer?.pointerId === event.pointerId) this.#clearHover();
            if (event.type === 'pointerleave') return;
        }
        const gesture = this.#gesture;
        if (gesture === null) {
            if (event.type === 'pointerenter' || event.type === 'pointermove' || event.type === 'pointerup') this.#trackHover(event);
            return;
        }
        if (gesture.pointerId !== event.pointerId || event.type === 'pointerenter') return;
        if (event.type === 'pointermove') {
            this.#extend(gesture, event);
            return;
        }
        if (event.type === 'pointerup' && !this.#extend(gesture, event)) return;
        this.#gesture = null;
        this.#release(gesture);
        const operation = event.type === 'pointerup' ? this.#buildOperation(gesture) : null;
        if (operation === null) {
            this.#host.onCancel();
            return;
        }
        this.#host.onCommit(operation);
        if (!this.#host.signal.aborted) this.#trackHover(event);
    }

    #begin(event: PointerEvent): void {
        if (this.#gesture !== null || !event.isPrimary || event.button !== 0 || !this.#host.canStart()) return;
        event.preventDefault();
        const { tool, width } = this.#host.resolveBrush();
        const capacity = this.#host.capacity(isDrawingShapeType(tool) ? 2 : 1, isDrawingShapeType(tool) ? 'shape' : 'stroke');
        if (capacity.type === 'capacity-rejected') {
            this.#host.onCapacityRejected();
            return;
        }
        const color = this.#host.resolveColor();
        this.#host.canvas.setPointerCapture(event.pointerId);
        const box = measureViewportBox(this.#host.canvas);
        const gesture: ActiveGesture = { pointerId: event.pointerId, pointerType: event.pointerType, style: { tool, color, width: this.#sourceWidth(width, box) }, points: [this.#mapPoint(event, box)] };
        this.#gesture = gesture;
        this.#preview(gesture);
    }

    #extend(gesture: ActiveGesture, event: PointerEvent): boolean {
        const samples = typeof event.getCoalescedEvents === 'function' ? event.getCoalescedEvents() : [];
        const box = measureViewportBox(this.#host.canvas);
        for (const sample of samples.length > 0 ? samples : [event]) {
            const point = this.#mapPoint(sample, box);
            if (isDrawingShapeType(gesture.style.tool)) {
                gesture.points[1] = point;
                continue;
            }
            const previous = gesture.points[gesture.points.length - 1];
            if (previous !== undefined && previous.x === point.x && previous.y === point.y) continue;
            if (this.#host.capacity(gesture.points.length + 1, 'stroke').type === 'capacity-rejected') {
                this.#reject(gesture);
                return false;
            }
            gesture.points.push(point);
        }
        this.#preview(gesture);
        return true;
    }

    #preview(gesture: ActiveGesture): void {
        this.#host.onPreview(this.#buildOperation(gesture));
    }

    #buildOperation(gesture: ActiveGesture): DrawingInkOperation | null {
        const { tool, color, width } = gesture.style;
        const start = gesture.points[0];
        if (start === undefined) return null;
        if (!isDrawingShapeType(tool)) return { type: 'stroke', tool, color, width, points: [...gesture.points] };
        const end = gesture.points[1];
        if (end === undefined || Math.max(Math.abs(end.x - start.x), Math.abs(end.y - start.y)) < MIN_SHAPE_EXTENT) return null;
        return { type: 'shape', shape: tool, color, width, start, end };
    }

    #mapPoint(event: PointerEvent, box: GeometryBox): DrawingSurfacePoint {
        return sourcePointFromPointer(this.#host.canvas, event, box);
    }
}

export { DrawingPointerInput };
