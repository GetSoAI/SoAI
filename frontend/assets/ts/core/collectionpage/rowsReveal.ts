/* SoAI - Shared collection rows reveal lifecycle [frontend/assets/ts/core/collectionpage/rowsReveal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getCancelAnimationFrame, getRequestAnimationFrame } from '@core/environment/public.ts';
import { areCollectionCardRevealAnimationsDisabled, armCollectionCardRevealTargetsAtIndex, clearCollectionCardRevealHydrating, markCollectionCardRevealHydrating, releaseCollectionCardReveal, stageCollectionCardReveal } from '@core/collectionpage/cardReveal.ts';

const FILE_BROWSER_ICON_REVEAL_STEP_MS = 8;

class CollectionRowsReveal {
    readonly #root: HTMLElement;
    readonly #requestAnimationFrame: (callback: FrameRequestCallback) => number;
    readonly #cancelAnimationFrame: (handle: number) => void;
    #releaseFrame: number | null = null;
    #autoRelease = true;

    readonly #selector: string;

    constructor(root: HTMLElement, selector: string) {
        this.#selector = selector;
        this.#root = root;
        this.#requestAnimationFrame = getRequestAnimationFrame();
        this.#cancelAnimationFrame = getCancelAnimationFrame();
    }

    reveal(rowsBody: HTMLElement, rows: Iterable<Element> = rowsBody.children): void {
        this.#cancelPendingRelease();
        const entries = this.#entryRows(rows);
        if (entries.length === 0) {
            if (this.#autoRelease) this.releaseNow();
            return;
        }
        stageCollectionCardReveal(this.#root, null);
        markCollectionCardRevealHydrating(rowsBody);
        try {
            entries.forEach((entry, index) => this.#armRevealTarget(entry, index));
        } finally {
            clearCollectionCardRevealHydrating(rowsBody);
        }
        if (this.#autoRelease) this.releaseNextFrame();
    }

    armCommittedRows(rows: readonly HTMLElement[]): void {
        this.#entryRows(rows).forEach((entry, index) => this.#armRevealTarget(entry, index));
    }

    #entryRows(rows: Iterable<Element>): HTMLElement[] {
        if (areCollectionCardRevealAnimationsDisabled(this.#root)) return [];
        return Array.from(rows).filter((row): row is HTMLElement => row instanceof HTMLElement && row.matches(this.#selector));
    }

    holdRelease(): void {
        this.#autoRelease = false;
        this.#cancelPendingRelease();
    }

    resumeAutoRelease(): void {
        this.#autoRelease = true;
    }

    releaseNow(): void {
        this.#cancelPendingRelease();
        releaseCollectionCardReveal(this.#root, null);
    }

    releaseNextFrame(): void {
        this.#cancelPendingRelease();
        this.#releaseFrame = this.#requestAnimationFrame(() => {
            this.#releaseFrame = null;
            releaseCollectionCardReveal(this.#root, null);
        });
    }

    dispose(): void {
        this.#cancelPendingRelease();
    }

    #cancelPendingRelease(): void {
        if (this.#releaseFrame === null) {
            return;
        }
        this.#cancelAnimationFrame(this.#releaseFrame);
        this.#releaseFrame = null;
    }

    #armRevealTarget(child: HTMLElement, index: number): void {
        if (this.#root.dataset['viewMode'] === 'icons') {
            armCollectionCardRevealTargetsAtIndex(child, index, FILE_BROWSER_ICON_REVEAL_STEP_MS);
            return;
        }
        armCollectionCardRevealTargetsAtIndex(child, index);
    }
}

export { CollectionRowsReveal };
