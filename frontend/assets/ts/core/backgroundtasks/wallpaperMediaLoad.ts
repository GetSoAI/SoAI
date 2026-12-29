/* SoAI - Bounded wallpaper media loading [frontend/assets/ts/core/backgroundtasks/wallpaperMediaLoad.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { WALLPAPER_READINESS_TIMEOUT_MS } from '@core/backgroundtasks/constants.ts';
import { dom } from '@core/dom/dom.ts';
import { createAbortError, raceWithAbortSignal, runWithAbortSignalScope, throwIfAborted } from '@core/errors/abort.ts';
import { withAbortableTimeout } from '@core/primitives/withAbortableTimeout.ts';
import type { WallpaperMedia } from '@core/theme/wallpaperMedia.ts';

type WallpaperMediaElement = HTMLImageElement | HTMLVideoElement;

const createWallpaperMediaElement = (media: WallpaperMedia): WallpaperMediaElement => {
    if (media === 'video') {
        const video = dom.create('video', { 'aria-hidden': 'true' });
        if (!(video instanceof HTMLVideoElement)) {
            throw new Error('Wallpaper layer element must be an HTMLVideoElement');
        }
        video.muted = true;
        video.defaultMuted = true;
        video.loop = true;
        video.playsInline = true;
        video.preload = 'auto';
        video.disablePictureInPicture = true;
        return video;
    }
    const image = dom.create('img', {
        alt: '',
        decoding: 'sync',
        draggable: false,
        'aria-hidden': 'true'
    });
    if (!(image instanceof HTMLImageElement)) {
        throw new Error('Wallpaper layer element must be an HTMLImageElement');
    }
    return image;
};

const awaitWallpaperMediaEvent = (element: WallpaperMediaElement, url: string, signal: AbortSignal): Promise<void> =>
    new Promise<void>((resolve, reject) => {
        throwIfAborted(signal);
        const readyEvent = element instanceof HTMLVideoElement ? 'loadeddata' : 'load';
        const cleanup = (): void => {
            element.removeEventListener(readyEvent, onReady);
            element.removeEventListener('error', onError);
            signal.removeEventListener('abort', onAbort);
        };
        const onReady = (): void => {
            cleanup();
            resolve();
        };
        const onError = (): void => {
            cleanup();
            reject(new Error(`Failed to load wallpaper media: ${url}`));
        };
        const onAbort = (): void => {
            cleanup();
            reject(createAbortError());
        };
        element.addEventListener(readyEvent, onReady, { once: true });
        element.addEventListener('error', onError, { once: true });
        signal.addEventListener('abort', onAbort, { once: true });
        element.src = url;
    });

const loadWallpaperMedia = (element: WallpaperMediaElement, url: string, signal: AbortSignal): Promise<void> =>
    withAbortableTimeout(
        (timeoutSignal) =>
            runWithAbortSignalScope([signal, timeoutSignal], async (loadSignal) => {
                await awaitWallpaperMediaEvent(element, url, loadSignal);
                if (element instanceof HTMLImageElement) await raceWithAbortSignal(element.decode(), loadSignal);
            }),
        { timeoutMs: WALLPAPER_READINESS_TIMEOUT_MS, timeoutMessage: `Wallpaper media did not become ready: ${url}` }
    );

const releaseWallpaperMedia = (element: WallpaperMediaElement): void => {
    if (element instanceof HTMLVideoElement) {
        element.pause();
        element.removeAttribute('src');
        element.load();
        return;
    }
    element.removeAttribute('src');
};

export { createWallpaperMediaElement, loadWallpaperMedia, releaseWallpaperMedia };
export type { WallpaperMediaElement };
