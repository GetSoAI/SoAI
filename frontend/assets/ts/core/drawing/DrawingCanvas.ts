/* SoAI - Ink and text projection on a source-pixel surface [frontend/assets/ts/core/drawing/DrawingCanvas.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getCancelAnimationFrame, getComputedStyleStrict, getRequestAnimationFrame } from '@core/environment/public.ts';
import { raceWithAbortSignal, runWithAbortSignalScope, throwIfAborted } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { BrushProjection, isBrushStroke, type BrushStroke } from '@core/drawing/BrushProjection.ts';
import { encodeCanvasImage } from '@core/media/canvasImageEncoding.ts';
import { withAbortableTimeout } from '@core/primitives/withAbortableTimeout.ts';
import { secondsToMs } from '@core/time/durations.ts';
import { uiFontFamily, type UiFontId } from '@core/ui/fontCatalog.ts';
import type { DrawingFreehandToolType, DrawingInkOperation, DrawingShapeType } from '@core/drawing/drawingCatalog.ts';
import { isDrawingText, type DrawingLayerEntry, type DrawingScene, type DrawingText } from '@core/drawing/drawingRecords.ts';
import type { DrawingSurface, DrawingSurfaceLimits } from '@core/drawing/editorContracts.ts';
import { paintDrawingOperation } from '@core/drawing/inkPainter.ts';
import { DrawingFonts } from '@core/drawing/drawingFonts.ts';
import { fitsDrawingSurface } from '@core/drawing/sourceGeometry.ts';
import { layoutDrawingText } from '@core/drawing/textPainter.ts';

const requireCanvasContext = (canvas: HTMLCanvasElement, options?: CanvasRenderingContext2DSettings): CanvasRenderingContext2D => {
    const context = canvas.getContext('2d', options);
    if (context === null) throw new Error('Drawing canvas 2D context is unavailable');
    return context;
};

type CanvasScene = DrawingScene<DrawingFreehandToolType, DrawingShapeType>;
type CanvasLayerEntry = DrawingLayerEntry<DrawingFreehandToolType, DrawingShapeType>;

class DrawingCanvas {
    readonly #canvas: HTMLCanvasElement;
    readonly #context: CanvasRenderingContext2D;
    readonly #committed: CanvasRenderingContext2D;
    readonly #source: DrawingSurface['source'];
    readonly #limits: DrawingSurfaceLimits;
    readonly #families = new Map<UiFontId, string>();
    readonly #fonts: DrawingFonts;
    readonly #onBrushFailure: (error: Error) => void;
    #brush: BrushProjection | null = null;
    #entries: readonly CanvasLayerEntry[] = [];
    #draftText: DrawingText | null = null;
    #placeholder: DrawingText | null = null;
    #preview: DrawingInkOperation | null = null;
    #frame: number | null = null;

    constructor(canvas: HTMLCanvasElement, surface: DrawingSurface, limits: DrawingSurfaceLimits, onBrushFailure: (error: Error) => void) {
        if (!fitsDrawingSurface(surface.width, surface.height, limits)) throw new Error('Drawing surface exceeds its pixel limits');
        this.#source = surface.source;
        this.#onBrushFailure = onBrushFailure;
        this.#limits = limits;
        this.#canvas = canvas;
        this.#fonts = new DrawingFonts(canvas.ownerDocument);
        this.#committed = requireCanvasContext(canvas.ownerDocument.createElement('canvas'), { willReadFrequently: true });
        this.#setSize(surface.width, surface.height);
        this.#context = requireCanvasContext(canvas);
    }

    preview(operation: DrawingInkOperation | null): void {
        if (operation === null) this.#clearPreview();
        this.#preview = operation;
        if (this.#frame !== null) return;
        this.#frame = getRequestAnimationFrame()(() => {
            this.#frame = null;
            this.#present();
        });
    }

    stage(operation: DrawingInkOperation): boolean {
        if (!isBrushStroke(operation)) return true;
        try {
            this.#extendBrush(operation);
            return true;
        } catch (error) {
            this.#clearPreview();
            this.#onBrushFailure(ensureError(error));
            this.#present();
            return false;
        }
    }

    commit(operation: DrawingInkOperation, scene: CanvasScene): void {
        if (isBrushStroke(operation)) {
            if (!this.#brush) throw new Error('Color brush was not staged');
            this.#brush.drawTo(this.#committed);
        } else paintDrawingOperation(this.#committed, operation);
        this.#clearPreview();
        this.#entries = scene.entries;
        this.#present();
    }

    setScene(scene: CanvasScene, placeholder: DrawingText | null = null): void {
        this.#clearPreview();
        this.#renderEntries(scene.entries);
        this.#draftText = scene.draftText;
        this.#placeholder = placeholder;
        this.#present();
    }

    measureText(text: DrawingText): ReturnType<typeof layoutDrawingText> {
        return layoutDrawingText(this.#context, text, this.fontFamily(text.font), false);
    }

    fontFamily(font: UiFontId): string {
        const cached = this.#families.get(font);
        if (cached !== undefined) return cached;
        const family = font === 'soai-sans' ? getComputedStyleStrict(this.#canvas).getPropertyValue('--font-family-drawing-default').trim() : uiFontFamily(this.#canvas, font);
        if (!family) throw new Error(`Missing drawing font family for ${font}`);
        this.#families.set(font, family);
        return family;
    }

    refreshFonts(): void {
        this.#families.clear();
        if (this.#entries.some(isDrawingText)) this.#renderEntries(this.#entries, true);
        this.#present();
    }

    async loadFonts(texts: readonly DrawingText[], signal: AbortSignal): Promise<void> {
        const samples = new Map<UiFontId, string>();
        for (const text of texts) samples.set(text.font, (samples.get(text.font) ?? '') + text.value);
        if (samples.size === 0) return;
        const fonts = this.#canvas.ownerDocument.fonts;
        await withAbortableTimeout(
            (timeoutSignal) =>
                runWithAbortSignalScope([signal, timeoutSignal], (scopeSignal) => {
                    throwIfAborted(scopeSignal);
                    const requests = Array.from(samples, async ([font, sample]) => Promise.all([fonts.load(`16px ${this.fontFamily(font)}`, sample), this.#fonts.load(font, sample)]));
                    return raceWithAbortSignal(Promise.all(requests), scopeSignal);
                }),
            { timeoutMs: secondsToMs(8), timeoutMessage: 'Drawing fonts did not become ready' }
        );
    }

    resize(width: number, height: number, scene: CanvasScene): void {
        if (this.#source.type !== 'sheet' || !fitsDrawingSurface(width, height, this.#limits)) throw new Error('Invalid drawing sheet size');
        if (width === this.#canvas.width && height === this.#canvas.height) return;
        this.#entries = [];
        this.#setSize(width, height);
        this.setScene(scene);
    }

    async exportPng(signal: AbortSignal): Promise<Blob> {
        throwIfAborted(signal);
        const labels = this.#entries.filter(isDrawingText);
        await this.loadFonts(labels, signal);
        throwIfAborted(signal);
        if (labels.length > 0) this.#renderEntries(this.#entries, true);
        const image = this.#canvas.ownerDocument.createElement('canvas');
        image.width = this.#canvas.width;
        image.height = this.#canvas.height;
        try {
            const context = requireCanvasContext(image);
            if (this.#source.type === 'sheet') {
                context.fillStyle = this.#source.color;
                context.fillRect(0, 0, image.width, image.height);
            } else {
                context.drawImage(this.#source.image, 0, 0, image.width, image.height);
            }
            context.drawImage(this.#committed.canvas, 0, 0);
            return await raceWithAbortSignal(encodeCanvasImage(image, 'image/png'), signal);
        } finally {
            image.width = 0;
            image.height = 0;
        }
    }

    dispose(): void {
        this.#fonts.dispose();
        this.#clearPreview();
        this.#committed.canvas.width = 0;
        this.#committed.canvas.height = 0;
    }

    #extendBrush(operation: BrushStroke): BrushProjection {
        const brush = (this.#brush ??= new BrushProjection(this.#committed, requireCanvasContext(this.#canvas.ownerDocument.createElement('canvas')), operation));
        brush.extend(operation.points);
        return brush;
    }

    #releaseBrush(): void {
        this.#brush?.dispose();
        this.#brush = null;
    }

    #clearPreview(): void {
        if (this.#frame !== null) getCancelAnimationFrame()(this.#frame);
        this.#frame = null;
        this.#preview = null;
        this.#releaseBrush();
    }

    #setSize(width: number, height: number): void {
        this.#canvas.width = width;
        this.#canvas.height = height;
        this.#committed.canvas.width = width;
        this.#committed.canvas.height = height;
    }

    #renderEntries(entries: readonly CanvasLayerEntry[], reset = false): void {
        const append = !reset && this.#entries.every((entry, index) => entries[index] === entry);
        const start = append ? this.#entries.length : 0;
        if (append && start === entries.length) return;
        this.#releaseBrush();
        const context = this.#committed;
        if (!append) context.clearRect(0, 0, context.canvas.width, context.canvas.height);
        for (const entry of entries.slice(start)) {
            if (isDrawingText(entry)) {
                this.#paintTextEntry(context, entry);
            } else if (isBrushStroke(entry)) {
                try {
                    this.#extendBrush(entry).drawTo(context);
                } finally {
                    this.#releaseBrush();
                }
            } else {
                paintDrawingOperation(context, entry);
            }
        }
        this.#entries = entries;
    }

    #paintTextEntry(context: CanvasRenderingContext2D, text: DrawingText): void {
        layoutDrawingText(context, text, this.fontFamily(text.font), true);
    }

    #present(): void {
        const preview = this.#preview;
        if (preview && isBrushStroke(preview) && !this.stage(preview)) return;
        const { width, height } = this.#canvas;
        this.#context.clearRect(0, 0, width, height);
        this.#context.drawImage(this.#committed.canvas, 0, 0);
        if (this.#brush) this.#brush.drawTo(this.#context);
        else if (preview) paintDrawingOperation(this.#context, preview);
        if (this.#draftText !== null) this.#paintTextEntry(this.#context, this.#draftText);
        if (this.#placeholder !== null) {
            this.#context.save();
            this.#context.globalAlpha = 0.55;
            this.#paintTextEntry(this.#context, this.#placeholder);
            this.#context.restore();
        }
        if (this.#source.type === 'sheet') {
            this.#context.save();
            this.#context.globalCompositeOperation = 'destination-over';
            this.#context.fillStyle = this.#source.color;
            this.#context.fillRect(0, 0, width, height);
            this.#context.restore();
        }
    }
}

export { DrawingCanvas };
