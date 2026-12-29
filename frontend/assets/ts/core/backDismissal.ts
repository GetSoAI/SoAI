/* SoAI - Back dismissal for transient surfaces [frontend/assets/ts/core/backDismissal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { getMatchMedia } from '@core/environment/public.ts';

interface BrowserCloseWatcher extends EventTarget {
    destroy(): void;
}

declare const CloseWatcher: new () => BrowserCloseWatcher;

const sessions = new WeakMap<Document, BackSession>();

class BackSession {
    readonly surfaces = new Map<Element, () => void>();
    readonly #document: Document;
    #watcher: BrowserCloseWatcher | null = null;

    constructor(documentRef: Document) {
        this.#document = documentRef;
        documentRef.addEventListener('core.navigation.back', this.#dismiss);
    }

    readonly #dismiss = (event: Event): void => {
        if (this.#document.fullscreenElement) {
            event.preventDefault();
            void this.#document.exitFullscreen().catch((error) => errorHandler.warn('Back', 'Failed to leave fullscreen', ensureError(error)));
            return;
        }
        for (const [surface, dismiss] of Array.from(this.surfaces).reverse()) {
            if (!surface.isConnected) {
                this.remove(surface);
                continue;
            }
            event.preventDefault();
            dismiss();
            return;
        }
    };

    observe(): void {
        if (this.#watcher || typeof CloseWatcher !== 'function' || !getMatchMedia()('(any-pointer: coarse)').matches) return;
        const watcher = new CloseWatcher();
        this.#watcher = watcher;
        watcher.addEventListener(
            'close',
            (event) => {
                this.#watcher = null;
                try {
                    this.#dismiss(event);
                } finally {
                    if (this.surfaces.size) this.observe();
                }
            },
            { once: true }
        );
    }

    remove(surface: Element): void {
        if (!this.surfaces.delete(surface) || this.surfaces.size) return;
        this.#document.removeEventListener('core.navigation.back', this.#dismiss);
        this.#watcher?.destroy();
        this.#watcher = null;
        sessions.delete(this.#document);
    }
}

export const setBackDismissal = (surface: Element, dismiss: (() => void) | null): void => {
    const documentRef = surface.ownerDocument;
    const current = sessions.get(documentRef);
    if (!dismiss) {
        current?.remove(surface);
        return;
    }
    const session = current ?? new BackSession(documentRef);
    sessions.set(documentRef, session);
    session.surfaces.set(surface, dismiss);
    session.observe();
};
