/* SoAI - Bounded Studio mask history and source-pixel rasterization [frontend/assets/ts/pages/studio/modals/maskDrawingDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { DRAWING_LIMITS } from '@core/drawing/drawingCatalog.ts';
import type { DrawingCapacityResult } from '@core/drawing/drawingRecords.ts';
import { paintDrawingOperation } from '@core/drawing/inkPainter.ts';
import type { MaskOperation } from '@pages/studio/contracts/imageInputDomain.ts';

const STUDIO_MASK_LIMITS = { side: 8192, pixels: 16_000_000 };
const MAX_MASK_PNG_BYTES = 64 * 1024 * 1024;

const pointsOf = (operation: MaskOperation): number => (operation.type === 'stroke' ? operation.points.length : 0);
const rasterPixelsOf = (operation: MaskOperation): number => (operation.type === 'raster' ? operation.image.width * operation.image.height : 0);

class MaskDrawing {
    readonly #operations: MaskOperation[];
    #length: number;
    #points: number;
    #rasterPixels: number;

    constructor(initial: readonly MaskOperation[]) {
        this.#operations = [...initial];
        this.#length = initial.length;
        this.#points = initial.reduce((sum, operation) => sum + pointsOf(operation), 0);
        this.#rasterPixels = initial.reduce((sum, operation) => sum + rasterPixelsOf(operation), 0);
    }

    capacity(points: number): DrawingCapacityResult {
        if (points > DRAWING_LIMITS.gesturePoints) return { type: 'capacity-rejected', limit: 'gesturePoints' };
        if (this.#length >= DRAWING_LIMITS.retainedOperations) return { type: 'capacity-rejected', limit: 'retainedOperations' };
        if (this.#points + points > DRAWING_LIMITS.retainedPoints) return { type: 'capacity-rejected', limit: 'retainedPoints' };
        return { type: 'available' };
    }

    commit(operation: MaskOperation): boolean {
        const points = pointsOf(operation);
        const rasterPixels = rasterPixelsOf(operation);
        if (this.capacity(points).type === 'capacity-rejected' || this.#rasterPixels + rasterPixels > STUDIO_MASK_LIMITS.pixels) return false;
        this.#operations.splice(this.#length, this.#operations.length - this.#length, operation);
        this.#length += 1;
        this.#points += points;
        this.#rasterPixels += rasterPixels;
        return true;
    }

    hasSelectionOperations(): boolean {
        const operation = this.#operations[this.#length - 1];
        return operation !== undefined && operation.type !== 'clear';
    }

    canUndo(): boolean {
        return this.#length > 0;
    }

    canRedo(): boolean {
        return this.#length < this.#operations.length;
    }

    undo(): void {
        const operation = this.#operations[this.#length - 1];
        if (operation === undefined) return;
        this.#length -= 1;
        this.#points -= pointsOf(operation);
        this.#rasterPixels -= rasterPixelsOf(operation);
    }

    redo(): void {
        const operation = this.#operations[this.#length];
        if (operation === undefined) return;
        this.#length += 1;
        this.#points += pointsOf(operation);
        this.#rasterPixels += rasterPixelsOf(operation);
    }

    visibleOperations(): readonly MaskOperation[] {
        return this.#operations.slice(0, this.#length);
    }
}

const paintMaskOperation = (context: CanvasRenderingContext2D, operation: MaskOperation, color: string): void => {
    if (operation.type === 'stroke') {
        paintDrawingOperation(context, operation.tool === 'brush' ? { ...operation, tool: 'pen' } : operation);
        return;
    }
    const { width, height } = context.canvas;
    if (operation.type === 'clear' || operation.type === 'raster') {
        context.clearRect(0, 0, width, height);
        if (operation.type === 'raster') context.drawImage(operation.image, 0, 0);
        return;
    }
    context.save();
    context.fillStyle = color;
    if (operation.type === 'invert') {
        context.globalCompositeOperation = 'xor';
        context.fillRect(0, 0, width, height);
    } else {
        context.globalCompositeOperation = operation.remove ? 'destination-out' : 'source-over';
        const { area } = operation;
        context.fillRect(area.x, area.y, area.width, area.height);
    }
    context.restore();
};

const readMaskPng = async (documentRef: Document, file: File, width: number, height: number, color: string): Promise<HTMLCanvasElement | null> => {
    if (file.type !== 'image/png' || file.size < 26 || file.size > MAX_MASK_PNG_BYTES) return null;
    const header = new DataView(await file.slice(0, 26).arrayBuffer());
    if (header.getUint32(0) !== 0x89504e47 || header.getUint32(4) !== 0x0d0a1a0a || header.getUint32(8) !== 13 || header.getUint32(12) !== 0x49484452) return null;
    if (header.getUint32(16) !== width || header.getUint32(20) !== height || (header.getUint8(25) !== 4 && header.getUint8(25) !== 6)) return null;
    const image = await createImageBitmap(file);
    try {
        if (image.width !== width || image.height !== height) return null;
        const canvas = documentRef.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        const context = canvas.getContext('2d', { willReadFrequently: true });
        if (context === null) throw new Error('Studio mask import needs a canvas context');
        context.drawImage(image, 0, 0);
        const pixels = context.getImageData(0, 0, width, height);
        let selected = false;
        for (let alpha = 3; alpha < pixels.data.length; alpha += 4) {
            const value = pixels.data[alpha];
            if (value !== 0 && value !== 255) return null;
            if (value === 0) selected = true;
            pixels.data[alpha] = value === 0 ? 255 : 0;
        }
        if (!selected) return null;
        context.putImageData(pixels, 0, 0);
        context.globalCompositeOperation = 'source-in';
        context.fillStyle = color;
        context.fillRect(0, 0, width, height);
        return canvas;
    } finally {
        image.close();
    }
};

const encodeMaskAlpha = (pixels: Uint8ClampedArray): number => {
    let selected = 0;
    for (let alpha = 3; alpha < pixels.length; alpha += 4) {
        const change = (pixels[alpha] ?? 0) >= 128;
        if (change) selected += 1;
        pixels[alpha - 3] = 0;
        pixels[alpha - 2] = 0;
        pixels[alpha - 1] = 0;
        pixels[alpha] = change ? 0 : 255;
    }
    return selected;
};

export { encodeMaskAlpha, MaskDrawing, paintMaskOperation, readMaskPng, STUDIO_MASK_LIMITS };
