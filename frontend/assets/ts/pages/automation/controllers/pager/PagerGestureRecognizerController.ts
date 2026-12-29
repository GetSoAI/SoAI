/* SoAI - Automation page pager gesture recognizer controller [frontend/assets/ts/pages/automation/controllers/pager/PagerGestureRecognizerController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureLayoutBox, measureLayoutPoint } from '@core/layout/elementGeometry.ts';
import { bindDragLifecycle, createDragClickSuppression } from '@core/ui/controls/dragGesture.ts';

type PagerCommitDirection = -1 | 1;

interface PagerGestureCallbacks {
    onPointerStart: () => void;
    onDragStart: () => void;
    onDragMove: (deltaPx: number) => number;
    onDragCancel: () => void;
    onDragCommit: (commit: PagerCommitDirection | null, velocityPxMs: number) => void;
}

interface PagerGestureRecognizerControllerDependencies {
    viewport: HTMLElement;
    isLocked: () => boolean;
    getViewportHeightPx: () => number;
    callbacks: PagerGestureCallbacks;
}

const DRAG_AXIS_LOCK_PX = 6;
const COMMIT_DISTANCE_RATIO = 0.25;
const COMMIT_VELOCITY_PX_MS = 0.4;
const VELOCITY_WINDOW_MS = 80;

class PagerGestureRecognizerController {
    readonly #dependencies: PagerGestureRecognizerControllerDependencies;
    #pointerId: number | null = null;
    #dragging = false;
    #startX = 0;
    #startY = 0;
    #pagingDelta = 0;
    readonly #clickSuppression = createDragClickSuppression();
    #unbind: (() => void) | null = null;
    #connectionSignal: AbortSignal | null = null;
    #velocitySamples: { t: number; y: number }[] = [];
    readonly disconnect = (): void => {
        this.#connectionSignal?.removeEventListener('abort', this.disconnect);
        this.#connectionSignal = null;
        this.#unbind?.();
        this.#unbind = null;
    };

    constructor(dependencies: PagerGestureRecognizerControllerDependencies) {
        this.#dependencies = dependencies;
    }

    connect(signal: AbortSignal): void {
        if (signal.aborted || this.#unbind) return;
        this.#connectionSignal = signal;
        const viewport = this.#dependencies.viewport;
        this.#unbind = bindDragLifecycle(viewport.ownerDocument, {
            pointerDown: (event) => {
                if (event instanceof PointerEvent) this.#handlePointerDown(event);
            },
            pointerMove: (event) => {
                if (event instanceof PointerEvent) this.#handlePointerMove(event);
            },
            active: () => (this.#pointerId === null ? null : { pointerId: this.#pointerId, dragging: this.#dragging, captureTarget: viewport }),
            finish: () => this.#handlePointerUp(),
            cancel: () => this.cancel(),
            suppression: this.#clickSuppression
        });
        signal.addEventListener('abort', this.disconnect, { once: true });
    }

    isDragging(): boolean {
        return this.#dragging;
    }

    cancel(): void {
        const wasDragging = this.#dragging;
        this.#releaseCapture();
        if (wasDragging) this.#dependencies.callbacks.onDragCancel();
    }

    #handlePointerDown(event: PointerEvent): void {
        if (!event.isPrimary) {
            this.cancel();
            return;
        }
        if (event.defaultPrevented || this.#dependencies.isLocked() || this.#pointerId !== null) {
            return;
        }
        if (event.pointerType === 'mouse' && event.button !== 0) {
            return;
        }
        const target = event.target;
        if (!(target instanceof Element) || !this.#dependencies.viewport.contains(target)) return;
        this.#dependencies.callbacks.onPointerStart();
        this.#clickSuppression.clear();
        if (target.closest(event.pointerType === 'mouse' ? 'button, a, input, textarea, select, [contenteditable="true"]' : 'input, textarea, select, [contenteditable="true"]')) {
            return;
        }
        const point = measureLayoutPoint(event, this.#dependencies.viewport);
        if (target instanceof HTMLElement && (target.scrollHeight > target.clientHeight || target.scrollWidth > target.clientWidth)) {
            const bounds = measureLayoutBox(target);
            if (point.x < bounds.left + target.clientLeft || point.x >= bounds.left + target.clientLeft + target.clientWidth || point.y >= bounds.top + target.clientTop + target.clientHeight) return;
        }
        this.#pointerId = event.pointerId;
        this.#dragging = false;
        this.#startX = point.x;
        this.#startY = point.y;
        this.#pagingDelta = 0;
        this.#velocitySamples = [{ t: performance.now(), y: this.#startY }];
    }

    #handlePointerMove(event: PointerEvent): void {
        if (this.#pointerId !== event.pointerId) {
            return;
        }
        if (this.#dependencies.isLocked()) {
            this.cancel();
            return;
        }
        const point = measureLayoutPoint(event, this.#dependencies.viewport);
        const dx = point.x - this.#startX;
        const dy = point.y - this.#startY;
        if (!this.#dragging) {
            const absDx = Math.abs(dx);
            const absDy = Math.abs(dy);
            if (Math.max(absDx, absDy) < DRAG_AXIS_LOCK_PX) {
                return;
            }
            if (absDy <= absDx) {
                this.cancel();
                return;
            }
            this.#dragging = true;
            this.#clickSuppression.suppress(this.#dependencies.viewport);
            this.#dependencies.viewport.setPointerCapture(event.pointerId);
            this.#dependencies.callbacks.onDragStart();
        }
        const now = performance.now();
        this.#velocitySamples.push({ t: now, y: point.y });
        while (this.#velocitySamples.length > 1) {
            const first = this.#velocitySamples[0];
            if (first === undefined || now - first.t <= VELOCITY_WINDOW_MS) {
                break;
            }
            this.#velocitySamples.shift();
        }
        this.#pagingDelta = this.#dependencies.callbacks.onDragMove(dy);
        event.preventDefault();
    }

    #handlePointerUp(): void {
        const wasDragging = this.#dragging;
        const paging = this.#pagingDelta;
        const velocity = this.#resolveVelocityPxPerMs();
        this.#releaseCapture();
        if (!wasDragging) {
            return;
        }
        const height = this.#dependencies.getViewportHeightPx();
        if (height <= 0 || paging === 0) {
            this.#dependencies.callbacks.onDragCommit(null, velocity);
            return;
        }
        const passDistance = Math.abs(paging) >= height * COMMIT_DISTANCE_RATIO;
        const velocityAgrees = velocity !== 0 && velocity < 0 === paging < 0;
        const passVelocity = velocityAgrees && Math.abs(velocity) >= COMMIT_VELOCITY_PX_MS;
        if (!passDistance && !passVelocity) {
            this.#dependencies.callbacks.onDragCommit(null, velocity);
            return;
        }
        const direction: PagerCommitDirection = paging < 0 ? 1 : -1;
        this.#dependencies.callbacks.onDragCommit(direction, velocity);
    }

    #releaseCapture(): void {
        const viewport = this.#dependencies.viewport;
        const pointerId = this.#pointerId;
        this.#pointerId = null;
        this.#dragging = false;
        if (pointerId !== null && viewport.hasPointerCapture(pointerId)) viewport.releasePointerCapture(pointerId);
    }

    #resolveVelocityPxPerMs(): number {
        if (this.#velocitySamples.length < 2) {
            return 0;
        }
        const first = this.#velocitySamples[0];
        const last = this.#velocitySamples[this.#velocitySamples.length - 1];
        if (first === undefined || last === undefined || performance.now() - last.t > VELOCITY_WINDOW_MS) {
            return 0;
        }
        const dt = last.t - first.t;
        if (dt <= 0) {
            return 0;
        }
        return (last.y - first.y) / dt;
    }
}

export { PagerGestureRecognizerController };
export type { PagerCommitDirection, PagerGestureCallbacks };
