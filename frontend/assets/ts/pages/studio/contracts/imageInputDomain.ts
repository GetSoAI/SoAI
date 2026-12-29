/* SoAI - Studio image intake and mask edit contracts [frontend/assets/ts/pages/studio/contracts/imageInputDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { DrawingStroke } from '@core/drawing/drawingCatalog.ts';

export interface StudioWorkspaceImageSelection {
    readonly references: ReadonlyMap<File, { path: string; sha256: string }>;
    readonly overflow: number;
}

export interface StudioImageIntake {
    readonly types: readonly string[];
    readonly capacity: number;
    isCurrent(): boolean;
    beginSelection?(): () => boolean;
    acquire(files: readonly File[], workspace?: StudioWorkspaceImageSelection, isSelectionCurrent?: () => boolean): Promise<boolean>;
}

export type StudioImageIntakeCapture = (signal: AbortSignal, reportWarning: (message: string) => void) => StudioImageIntake;

export type MaskArea = Readonly<{ x: number; y: number; width: number; height: number }>;
export type MaskOperation = DrawingStroke | Readonly<{ type: 'area'; area: MaskArea; remove: boolean } | { type: 'invert' } | { type: 'raster'; image: HTMLCanvasElement } | { type: 'clear' }>;
