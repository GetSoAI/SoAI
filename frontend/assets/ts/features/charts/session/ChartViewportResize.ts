/* SoAI - Chart viewport resize coordination [frontend/assets/ts/features/charts/session/ChartViewportResize.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

interface ChartViewportResizeDependencies {
    surface: { subscribeResize(listener: () => void): () => void };
    viewport: { syncToSeries(): void };
    renderer: { flush(): void };
}

class ChartViewportResize {
    readonly #surface: ChartViewportResizeDependencies['surface'];
    readonly #viewport: ChartViewportResizeDependencies['viewport'];
    readonly #renderer: ChartViewportResizeDependencies['renderer'];
    #unsubscribe: (() => void) | null = null;

    constructor({ surface, viewport, renderer }: ChartViewportResizeDependencies) {
        this.#surface = surface;
        this.#viewport = viewport;
        this.#renderer = renderer;
    }

    initialize(signal: AbortSignal): void {
        signal.throwIfAborted();
        if (this.#unsubscribe) return;
        this.#unsubscribe = this.#surface.subscribeResize(() => {
            this.#viewport.syncToSeries();
            this.#renderer.flush();
        });
    }

    destroy(): void {
        this.#unsubscribe?.();
        this.#unsubscribe = null;
    }
}

export { ChartViewportResize };
export type { ChartViewportResizeDependencies };
