/* SoAI - Redraw scheduling for elements whose layout size changes [frontend/assets/ts/core/layout/elementResizeRedraw.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureElementLayoutDimensions, type GeometryDimensions } from '@core/layout/elementGeometry.ts';
import { getCancelAnimationFrame, getRequestAnimationFrame } from '@core/environment/public.ts';

const MOUNT_SIZE_TOLERANCE_PIXELS = 0.5;

class ElementResizeRedrawWatcher {
    readonly #measureDimensions: (element: HTMLElement) => GeometryDimensions;
    readonly #tolerancePixels: number;
    readonly #resolveViewport: ((element: HTMLElement) => Element | null) | null;
    #viewport: Element | null = null;
    #mount: HTMLElement | null = null;
    #observer: ResizeObserver | null = null;
    #redraw: (() => void) | null = null;
    #frameId: number | null = null;
    #renderedWidth = 0;
    #renderedHeight = 0;

    constructor({ measureDimensions = measureElementLayoutDimensions, tolerancePixels = MOUNT_SIZE_TOLERANCE_PIXELS, resolveViewport = null }: { measureDimensions?: (element: HTMLElement) => GeometryDimensions; tolerancePixels?: number; resolveViewport?: ((element: HTMLElement) => Element | null) | null } = {}) {
        if (!Number.isFinite(tolerancePixels) || tolerancePixels < 0) throw new Error('Element resize tolerance must be finite and non-negative');
        this.#measureDimensions = measureDimensions;
        this.#tolerancePixels = tolerancePixels;
        this.#resolveViewport = resolveViewport;
    }

    observe(mount: HTMLElement, redraw: () => void): void {
        if (this.#mount === mount && this.#observer !== null) {
            this.#redraw = redraw;
            return;
        }
        this.disconnect();
        const ResizeObserverConstructor = mount.ownerDocument.defaultView?.ResizeObserver;
        if (typeof ResizeObserverConstructor !== 'function') {
            throw new Error('Element resize redraw requires ResizeObserver');
        }
        const box = this.#measureDimensions(mount);
        this.#mount = mount;
        this.#redraw = redraw;
        this.#renderedWidth = box.width;
        this.#renderedHeight = box.height;
        const observer = new ResizeObserverConstructor((_entries, deliveredObserver): void => {
            if (this.#observer === deliveredObserver) this.scheduleRedraw();
        });
        this.#observer = observer;
        observer.observe(mount);
        this.#refreshViewport();
    }

    refresh(): void {
        this.prepareRefresh()?.();
    }

    prepareRefresh(): (() => void) | null {
        this.#cancelScheduledRedraw();
        return this.#resolveRedraw(true);
    }

    #cancelScheduledRedraw(): void {
        if (this.#frameId !== null) getCancelAnimationFrame()(this.#frameId);
        this.#frameId = null;
    }

    disconnect(): void {
        this.#cancelScheduledRedraw();
        this.#observer?.disconnect();
        this.#observer = null;
        this.#mount = null;
        this.#viewport = null;
        this.#redraw = null;
        this.#renderedWidth = 0;
        this.#renderedHeight = 0;
    }

    scheduleRedraw(): void {
        if (this.#frameId !== null || this.#mount === null || this.#observer === null) {
            return;
        }
        const frame = getRequestAnimationFrame()((): void => {
            if (this.#frameId !== frame) return;
            this.#frameId = null;
            this.#resolveRedraw(false)?.();
        });
        this.#frameId = frame;
    }

    #refreshViewport(): boolean {
        const viewport = this.#mount ? (this.#resolveViewport?.(this.#mount) ?? null) : null;
        if (viewport === this.#viewport) return false;
        if (this.#viewport && this.#viewport !== this.#mount) this.#observer?.unobserve(this.#viewport);
        this.#viewport = viewport;
        if (viewport && viewport !== this.#mount) this.#observer?.observe(viewport);
        return true;
    }

    #resolveRedraw(force: boolean): (() => void) | null {
        const mount = this.#mount;
        const redraw = this.#redraw;
        if (mount === null || redraw === null || !mount.isConnected) {
            return null;
        }
        const box = this.#measureDimensions(mount);
        if (this.#resolveViewport !== null && (box.width <= 0 || box.height <= 0)) {
            this.#renderedWidth = 0;
            this.#renderedHeight = 0;
            return null;
        }
        const sourceChanged = this.#refreshViewport();
        if (!force && !sourceChanged && ((box.width === this.#renderedWidth && box.height === this.#renderedHeight) || (Math.abs(box.width - this.#renderedWidth) < this.#tolerancePixels && Math.abs(box.height - this.#renderedHeight) < this.#tolerancePixels))) {
            return null;
        }
        this.#renderedWidth = box.width;
        this.#renderedHeight = box.height;
        return redraw;
    }
}

export { ElementResizeRedrawWatcher };
