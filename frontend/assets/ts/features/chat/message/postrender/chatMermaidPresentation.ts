/* SoAI - Chat diagram presentation change ownership [frontend/assets/ts/features/chat/message/postrender/chatMermaidPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { getMutationObserverCtor } from '@core/environment/public.ts';
import { scheduleRequiredRender } from '@core/runtime/animationFrames.ts';

class ChatMermaidPresentation {
    readonly #documentRef: Document;
    readonly #refresh: (root: HTMLElement) => void;
    readonly #roots = new Set<HTMLElement>();
    #observer: MutationObserver | null = null;
    #cancelFrame: (() => void) | null = null;

    constructor(documentRef: Document, refresh: (root: HTMLElement) => void) {
        this.#documentRef = documentRef;
        this.#refresh = refresh;
    }

    track(target: HTMLElement): void {
        if (!target.matches('.mermaid-container') && dom.resolve('.mermaid-container', target) === null) return;
        const owner = target.closest('.chat-container') ?? target;
        if (!(owner instanceof HTMLElement) || this.#roots.has(owner)) return;
        if (this.#observer === null) {
            const Observer = getMutationObserverCtor();
            this.#observer = new Observer(() => this.#schedule());
            this.#observe(this.#documentRef.documentElement);
            this.#observe(this.#documentRef.body);
        }
        this.#roots.add(owner);
        this.#observe(owner);
    }

    dispose(): void {
        this.#cancelFrame?.();
        this.#cancelFrame = null;
        this.#observer?.disconnect();
        this.#observer = null;
        this.#roots.clear();
    }

    #observe(root: HTMLElement): void {
        this.#observer?.observe(root, { attributes: true, attributeFilter: ['class', 'style', 'data-interface-scale'] });
    }

    #schedule(): void {
        if (this.#cancelFrame !== null) return;
        this.#cancelFrame = scheduleRequiredRender(() => {
            this.#cancelFrame = null;
            for (const root of this.#roots) {
                if (root.isConnected) this.#refresh(root);
                else this.#roots.delete(root);
            }
            if (this.#roots.size === 0) this.dispose();
        });
    }
}

export { ChatMermaidPresentation };
