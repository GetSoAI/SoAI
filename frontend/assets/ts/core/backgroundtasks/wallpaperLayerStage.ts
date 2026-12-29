/* SoAI - Crossfading wallpaper media layer stage [frontend/assets/ts/core/backgroundtasks/wallpaperLayerStage.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createWallpaperMediaElement, loadWallpaperMedia, releaseWallpaperMedia, type WallpaperMediaElement } from '@core/backgroundtasks/wallpaperMediaLoad.ts';
import { dom } from '@core/dom/dom.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { waitForElementAnimations } from '@core/pageTransitions.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import type { WallpaperMedia } from '@core/theme/wallpaperMedia.ts';

interface WallpaperLayerStage {
    container: HTMLElement;
    layerClass: string;
}

const resolveWallpaperLayers = (stage: WallpaperLayerStage): WallpaperMediaElement[] => dom.resolveAll(`.${stage.layerClass}`, stage.container).filter((element): element is WallpaperMediaElement => element instanceof HTMLImageElement || element instanceof HTMLVideoElement);

const resolveWallpaperLayer = (stage: WallpaperLayerStage): WallpaperMediaElement | null => resolveWallpaperLayers(stage).at(-1) ?? null;

const retireWallpaperLayers = (layers: readonly WallpaperMediaElement[]): void => {
    for (const layer of layers) {
        releaseWallpaperMedia(layer);
        layer.remove();
    }
};

const isPresentedWallpaperLayer = (layer: WallpaperMediaElement | null, url: string, media: WallpaperMedia): boolean => layer !== null && layer.getAttribute('src') === url && layer instanceof HTMLVideoElement === (media === 'video');

const insertWallpaperLayer = (stage: WallpaperLayerStage, layer: WallpaperMediaElement): void => {
    const outgoing = resolveWallpaperLayers(stage);
    dom.insertBefore(stage.container, layer, outgoing.at(-1)?.nextElementSibling ?? stage.container.firstElementChild);
    dom.flush();
    if (outgoing.length > 0) {
        terminateHandledPromise(waitForElementAnimations(layer).finally(() => retireWallpaperLayers(outgoing)));
    }
};

const presentWallpaperMedia = async (stage: WallpaperLayerStage, url: string, media: WallpaperMedia, signal: AbortSignal): Promise<void> => {
    const layer = createWallpaperMediaElement(media);
    layer.classList.add(stage.layerClass);
    try {
        await loadWallpaperMedia(layer, url, signal);
        throwIfAborted(signal);
    } catch (error) {
        releaseWallpaperMedia(layer);
        throw error;
    }
    insertWallpaperLayer(stage, layer);
};

export { isPresentedWallpaperLayer, presentWallpaperMedia, resolveWallpaperLayer, resolveWallpaperLayers, retireWallpaperLayers };
export type { WallpaperLayerStage };
