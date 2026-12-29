/* SoAI - Settings wallpaper preview media controller [frontend/assets/ts/pages/settings/controllers/thememanager/wallpaperPreviewController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isPresenceExiting } from '@core/animations/presence/public.ts';
import { isPresentedWallpaperLayer, presentWallpaperMedia, resolveWallpaperLayer, resolveWallpaperLayers, retireWallpaperLayers, type WallpaperLayerStage } from '@core/backgroundtasks/wallpaperLayerStage.ts';
import { CSS_CLASSES } from '@core/cssConstants.ts';
import type { PageResources } from '@core/routing/pages/basepagecore/PageResources.ts';
import { dom } from '@core/dom/dom.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { syncWallpaperVideoPlayback, type WallpaperMedia } from '@core/theme/wallpaperMedia.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';

interface WallpaperPreviewSource {
    url: string;
    media: WallpaperMedia;
}

interface WallpaperPreviewElements {
    container: HTMLElement;
    preview: HTMLElement;
    busy: HTMLElement;
}

type WallpaperPreviewTimers = Pick<PageResources, 'setTimeout' | 'clearTimer'>;

const WALLPAPER_PREVIEW_LAYER_CLASS = 'wallpaper-preview-layer';
const WALLPAPER_PREVIEW_BUSY_DELAY_MS = 250;

const isSameSource = (left: WallpaperPreviewSource, right: WallpaperPreviewSource): boolean => left.url === right.url && left.media === right.media;

class WallpaperPreviewController {
    readonly #elements: WallpaperPreviewElements;
    readonly #timers: WallpaperPreviewTimers;
    readonly #stage: WallpaperLayerStage;
    #pendingLoad: { source: WallpaperPreviewSource; controller: AbortController } | null = null;
    #busyDepth = 0;

    constructor(elements: WallpaperPreviewElements, timers: WallpaperPreviewTimers) {
        this.#elements = elements;
        this.#timers = timers;
        this.#stage = { container: elements.preview, layerClass: WALLPAPER_PREVIEW_LAYER_CLASS };
    }

    show(source: WallpaperPreviewSource | null): void {
        if (source !== null && this.#pendingLoad !== null && isSameSource(this.#pendingLoad.source, source)) {
            return;
        }
        this.#cancelPendingLoad();
        if (source === null) {
            this.#pauseLayers();
            return;
        }
        if (isPresentedWallpaperLayer(resolveWallpaperLayer(this.#stage), source.url, source.media)) {
            this.syncPlayback();
            return;
        }
        const { preview } = this.#elements;
        if (preview.classList.contains(CSS_CLASSES.HIDDEN) && !isPresenceExiting(preview)) {
            retireWallpaperLayers(resolveWallpaperLayers(this.#stage));
        }
        terminateHandledPromise(this.#loadLayer(source));
    }

    holdBusy(): () => void {
        let held = true;
        this.#setBusyDepth(this.#busyDepth + 1);
        return () => {
            if (!held) return;
            held = false;
            this.#setBusyDepth(this.#busyDepth - 1);
        };
    }

    syncPlayback(): void {
        const layer = resolveWallpaperLayer(this.#stage);
        if (layer instanceof HTMLVideoElement) syncWallpaperVideoPlayback(layer);
    }

    dispose(): void {
        this.#cancelPendingLoad();
        retireWallpaperLayers(resolveWallpaperLayers(this.#stage));
        this.#setBusyDepth(0);
    }

    async #loadLayer(source: WallpaperPreviewSource): Promise<void> {
        const load = { source, controller: new AbortController() };
        const releaseBusy = this.#busyDepth > 0 ? this.holdBusy() : this.#holdBusyAfterDelay();
        this.#pendingLoad = load;
        try {
            await presentWallpaperMedia(this.#stage, source.url, source.media, load.controller.signal);
            this.syncPlayback();
        } catch (error) {
            if (!isAbortError(error)) errorHandler.warn('Settings', 'Wallpaper preview failed to load', ensureError(error));
        } finally {
            if (this.#pendingLoad === load) this.#pendingLoad = null;
            releaseBusy();
        }
    }

    #holdBusyAfterDelay(): () => void {
        let release: (() => void) | null = null;
        const timer = this.#timers.setTimeout(() => {
            release = this.holdBusy();
        }, WALLPAPER_PREVIEW_BUSY_DELAY_MS);
        return () => {
            this.#timers.clearTimer(timer);
            release?.();
            release = null;
        };
    }

    #cancelPendingLoad(): void {
        this.#pendingLoad?.controller.abort();
        this.#pendingLoad = null;
    }

    #pauseLayers(): void {
        for (const layer of resolveWallpaperLayers(this.#stage)) {
            if (layer instanceof HTMLVideoElement) layer.pause();
        }
    }

    #setBusyDepth(depth: number): void {
        this.#busyDepth = Math.max(0, depth);
        const busy = this.#busyDepth > 0;
        dom.setVisibility(this.#elements.busy, busy);
        setAriaBusy(this.#elements.container, busy);
    }
}

export { WallpaperPreviewController };
export type { WallpaperPreviewSource };
