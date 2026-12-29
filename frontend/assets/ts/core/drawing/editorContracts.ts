/* SoAI - Drawing editor host and pointer contracts [frontend/assets/ts/core/drawing/editorContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { DrawingCapacityResult, DrawingLimits } from '@core/drawing/drawingRecords.ts';
import type { DrawingInkOperation, DrawingToolType } from '@core/drawing/drawingCatalog.ts';

type DrawingStyle = Readonly<{
    tool: DrawingToolType;
    color: string;
    width: number;
}>;

interface DrawingPointerInputHost {
    canvas: HTMLCanvasElement;
    layer: HTMLElement;
    viewport: HTMLElement;
    signal: AbortSignal;
    useDisplayStrokeWidth: boolean;
    canStart(): boolean;
    canHover(): boolean;
    resolveBrush(): Pick<DrawingStyle, 'tool' | 'width'>;
    resolveColor(): string;
    capacity(points: number, type: 'stroke' | 'shape'): DrawingCapacityResult;
    onCapacityRejected(): void;
    onPreview(operation: DrawingInkOperation | null): void;
    onCommit(operation: DrawingInkOperation): void;
    onCancel(): void;
}

type DrawingSurface = Readonly<{
    width: number;
    height: number;
    source: Readonly<{ type: 'sheet'; color: string }> | Readonly<{ type: 'image'; image: HTMLImageElement }>;
}>;

type DrawingSurfaceLimits = Readonly<{ side: number; pixels: number }>;

type DrawingDraftState = Readonly<{ dirty: boolean; canSave: boolean; editingText: boolean; busy: boolean }>;

type DrawingEditorMount = Readonly<{
    id: string;
    root: HTMLElement;
    canvas: HTMLCanvasElement;
    layer: HTMLElement;
    viewport: HTMLElement;
    saveButton: HTMLButtonElement;
    resizeHandle?: HTMLElement;
}>;

interface DrawingEditorHost {
    readonly surface: DrawingSurface;
    readonly surfaceLimits: DrawingSurfaceLimits;
    readonly historyLimits: DrawingLimits;
    readonly signal: AbortSignal;
    readonly panAvailable?: boolean;
    readonly useDisplayStrokeWidth?: boolean;
    canInteract(): boolean;
    onDraftChange(draft: DrawingDraftState): void;
    onPanChange?(panning: boolean): void;
    save(blob: Blob, signal: AbortSignal): void | Promise<void>;
    onSaveError(error: Error): void;
}

export type { DrawingDraftState, DrawingEditorHost, DrawingEditorMount, DrawingPointerInputHost, DrawingStyle, DrawingSurface, DrawingSurfaceLimits };
