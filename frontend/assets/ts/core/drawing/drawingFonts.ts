/* SoAI - Local font loading for drawing annotations [frontend/assets/ts/core/drawing/drawingFonts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveAssetPath } from '@core/assetPaths.ts';
import type { UiFontId } from '@core/ui/fontCatalog.ts';

const DRAWING_FONT_FILES: Partial<Record<UiFontId, readonly [string, string]>> = {
    'atkinson-hyperlegible-next': ['Atkinson Hyperlegible Next', 'drawing/atkinson-hyperlegible-next/atkinson-hyperlegible-next.woff2'],
    'barlow-condensed': ['Barlow Condensed', 'drawing/barlow-condensed/barlow-condensed.woff2'],
    'archivo-black': ['Archivo Black', 'drawing/archivo-black/archivo-black.woff2'],
    fraunces: ['Fraunces', 'drawing/fraunces/fraunces.woff2'],
    caveat: ['Caveat', 'drawing/caveat/caveat.ttf'],
    'jetbrains-mono': ['JetBrains Mono', 'drawing/jetbrains-mono/jetbrains-mono.woff2'],
    cinzel: ['Cinzel', 'drawing/cinzel/cinzel.ttf']
};

class DrawingFonts {
    readonly #document: Document;
    readonly #pending = new Map<string, Promise<void>>();
    #disposed = false;

    constructor(document: Document) {
        this.#document = document;
    }

    async load(font: UiFontId, sample: string): Promise<void> {
        const required: Promise<void>[] = [];
        const selected = DRAWING_FONT_FILES[font];
        if (selected) required.push(this.#loadFace(selected[0], selected[1]));
        if (/[\u0000-\u052f\u1e00-\u1fff]/u.test(sample)) required.push(this.#loadFace('Drawing Noto Sans', 'noto/NotoSans-Regular.ttf'));
        if (/[\u0590-\u05ff]/u.test(sample)) required.push(this.#loadFace('Drawing Noto Hebrew', 'noto/NotoSansHebrew-Regular.ttf'));
        if (/[\u0900-\u097f]/u.test(sample)) required.push(this.#loadFace('Drawing Noto Devanagari', 'noto/NotoSansDevanagari-Regular.ttf'));
        if (/[\u0e00-\u0e7f]/u.test(sample)) required.push(this.#loadFace('Drawing Noto Thai', 'noto/NotoSansThai-Regular.ttf'));
        if (font === 'soai-sans') required.push(this.#document.fonts.load('16px SoAIType', sample).then(() => undefined));
        if (/[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]/u.test(sample)) required.push(this.#document.fonts.load('16px "SoAI Arabic"', sample).then(() => undefined));
        await Promise.all(required);
    }

    dispose(): void {
        this.#disposed = true;
    }

    #loadFace(family: string, path: string): Promise<void> {
        const existing = this.#pending.get(path);
        if (existing) return existing;
        const face = new FontFace(family, `url("${resolveAssetPath(`fonts/${path}`)}")`);
        const promise = face
            .load()
            .then((loaded) => {
                if (!this.#disposed) this.#document.fonts.add(loaded);
            })
            .catch((error: Error) => {
                this.#pending.delete(path);
                throw error;
            });
        this.#pending.set(path, promise);
        return promise;
    }
}

export { DrawingFonts };
