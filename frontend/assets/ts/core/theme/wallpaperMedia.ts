/* SoAI - Wallpaper media types and video playback policy [frontend/assets/ts/core/theme/wallpaperMedia.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isReducedAnimationScope, REDUCED_MOTION_MEDIA_QUERY } from '@core/animations/speed.ts';
import { getDocument, getMatchMedia, getMutationObserverCtor } from '@core/environment/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';

type WallpaperMedia = 'image' | 'video';

const WALLPAPER_FILE_TYPES: readonly string[] = Object.freeze(['image/png', 'image/jpeg', 'image/gif', 'image/webp', 'video/mp4', 'video/webm']);
const WALLPAPER_FILE_ACCEPT = WALLPAPER_FILE_TYPES.join(',');

const isWallpaperMedia = (value: JsonValue | undefined): value is WallpaperMedia => value === 'image' || value === 'video';

const resolveWallpaperMedia = (mimeType: string | null | undefined): WallpaperMedia => (mimeType?.startsWith('video/') ? 'video' : 'image');

const isWallpaperFile = (file: File): boolean => WALLPAPER_FILE_TYPES.includes(file.type);

const syncWallpaperVideoPlayback = (video: HTMLVideoElement): void => {
    if (!video.hasAttribute('src')) {
        return;
    }
    if (video.ownerDocument.hidden || isReducedAnimationScope(video)) {
        video.pause();
        return;
    }
    if (!video.paused) {
        return;
    }
    void video.play().catch((error) => {
        errorHandler.debug('WallpaperMedia', 'Wallpaper video playback was not started', ensureError(error));
    });
};

const bindWallpaperVideoPlaybackPolicy = (sync: () => void): (() => void) => {
    const documentRef = getDocument();
    const reducedMotion = getMatchMedia()(REDUCED_MOTION_MEDIA_QUERY);
    const MutationObserverConstructor = getMutationObserverCtor();
    const observer = new MutationObserverConstructor(sync);
    if (documentRef.body) {
        observer.observe(documentRef.body, { attributes: true, attributeFilter: ['class'] });
    }
    observer.observe(documentRef.documentElement, { attributes: true, attributeFilter: ['data-transition-level'] });
    documentRef.addEventListener('visibilitychange', sync);
    reducedMotion.addEventListener('change', sync);
    return () => {
        observer.disconnect();
        documentRef.removeEventListener('visibilitychange', sync);
        reducedMotion.removeEventListener('change', sync);
    };
};

export { bindWallpaperVideoPlaybackPolicy, isWallpaperFile, isWallpaperMedia, resolveWallpaperMedia, syncWallpaperVideoPlayback, WALLPAPER_FILE_ACCEPT };
export type { WallpaperMedia };
