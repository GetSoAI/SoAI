/* SoAI - Neon Run canvas contexts and deterministic scenery [frontend/assets/ts/features/about/neonrun/canvas.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export const horizonShare = 0.54;

export function canvasBrush(canvas: HTMLCanvasElement): CanvasRenderingContext2D {
    const brush = canvas.getContext('2d');
    if (!brush) throw new Error('Neon Run requires a 2D canvas');
    return brush;
}

export function seededRandom(seed: number): () => number {
    return () => {
        seed = (seed * 16807) % 2147483647;
        return seed / 2147483647;
    };
}
