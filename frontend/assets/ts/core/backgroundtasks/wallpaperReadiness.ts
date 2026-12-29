/* SoAI - Shared background tasks wallpaper readiness [frontend/assets/ts/core/backgroundtasks/wallpaperReadiness.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { CONTENT_CHECK_DELAY_MS, WALLPAPER_BROWSER_CACHE_KEY, WALLPAPER_READINESS_TIMEOUT_MS } from '@core/backgroundtasks/constants.ts';
import { createWallpaperMediaElement, loadWallpaperMedia, releaseWallpaperMedia } from '@core/backgroundtasks/wallpaperMediaLoad.ts';
import { normalizeOverlayValue } from '@core/backgroundtasks/state.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { sleepMsAbortable } from '@core/primitives/sleepMsAbortable.ts';
import { LifecycleScope, type LifecycleRun } from '@core/lifecycle/lifecycleScope.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { monotonicMs } from '@core/time/clock.ts';
import { awaitPresentationFrame } from '@core/runtime/animationFrames.ts';
import { withTimeout } from '@core/primitives/withTimeout.ts';
import { removeStorageKey, readStorageJson, writeStorageJson } from '@core/storage/ttlStorageCache.ts';
import { isFiniteNumber, isObject, isString } from '@core/typeGuards.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import { isWallpaperMedia, type WallpaperMedia } from '@core/theme/wallpaperMedia.ts';

interface CachedWallpaperRecord {
    url: string;
    media: WallpaperMedia;
    overlay: number;
    timestamp: number;
}

const EARLY_WALLPAPER_ATTRIBUTE = 'data-soai-early-wallpaper';
const EARLY_WALLPAPER_PENDING_ATTRIBUTE = 'data-soai-early-wallpaper-pending';
const EARLY_WALLPAPER_READY_ATTRIBUTE = 'data-soai-early-wallpaper-ready';
const WALLPAPER_READINESS_MODULE_ID = 'WallpaperReadiness';

let activeWallpaper: { url: string; media: WallpaperMedia; promise: Promise<void>; scope: LifecycleScope; run: LifecycleRun } | null = null;
let fadeTimer: ReturnType<typeof setTimeout> | null = null;

const resolveWallpaperUrl = (url: string): URL => new URL(url.trim(), window.location.href);

const normalizeCachedWallpaperUrl = (url: string): string | null => {
    try {
        const parsed = resolveWallpaperUrl(url);
        if ((parsed.protocol !== 'http:' && parsed.protocol !== 'https:') || parsed.origin !== window.location.origin) {
            return null;
        }
        return parsed.href;
    } catch (error) {
        errorHandler.warn(WALLPAPER_READINESS_MODULE_ID, 'Cached wallpaper URL normalization failed', ensureError(error));
        return null;
    }
};

const parseCachedWallpaperRecord = (value: JsonObject): CachedWallpaperRecord | null => {
    const url = value['url'];
    const overlay = value['overlay'];
    const timestamp = value['timestamp'];
    const media = value['media'] === undefined ? 'image' : value['media'];
    if (!isString(url) || !url.trim() || !isWallpaperMedia(media)) {
        return null;
    }
    const normalizedUrl = normalizeCachedWallpaperUrl(url);
    if (!normalizedUrl) {
        return null;
    }
    if (!isFiniteNumber(overlay) || !isFiniteNumber(timestamp)) {
        return null;
    }
    return {
        url: normalizedUrl,
        media,
        overlay: normalizeOverlayValue(overlay),
        timestamp
    };
};

const readCachedWallpaperRecord = (): CachedWallpaperRecord | null => {
    const value = readStorageJson('localStorage', WALLPAPER_BROWSER_CACHE_KEY);
    if (!isObject(value)) {
        return null;
    }
    return parseCachedWallpaperRecord(value);
};

const preloadWallpaper = async (url: string, media: WallpaperMedia, signal: AbortSignal): Promise<void> => {
    const element = createWallpaperMediaElement(media);
    try {
        await loadWallpaperMedia(element, url, signal);
    } finally {
        releaseWallpaperMedia(element);
    }
};

const setRootEarlyWallpaperReady = (): void => {
    document.documentElement.removeAttribute(EARLY_WALLPAPER_PENDING_ATTRIBUTE);
    document.documentElement.setAttribute(EARLY_WALLPAPER_READY_ATTRIBUTE, 'true');
};

const clearRootEarlyWallpaperState = (): void => {
    document.documentElement.removeAttribute(EARLY_WALLPAPER_ATTRIBUTE);
    document.documentElement.removeAttribute(EARLY_WALLPAPER_PENDING_ATTRIBUTE);
    document.documentElement.removeAttribute(EARLY_WALLPAPER_READY_ATTRIBUTE);
};

const setActiveWallpaperReadiness = (url: string, media: WallpaperMedia): Promise<void> => {
    if (!url.trim()) throw new Error('Wallpaper readiness requires a non-empty URL');
    const normalizedUrl = resolveWallpaperUrl(url).href;
    if (activeWallpaper?.url === normalizedUrl && activeWallpaper.media === media) return activeWallpaper.promise;
    if (fadeTimer !== null) clearTimeout(fadeTimer);
    fadeTimer = null;
    activeWallpaper?.scope.abort('wallpaper-source-replaced');
    const scope = new LifecycleScope();
    const run = scope.begin('wallpaper-source');
    const promise = preloadWallpaper(normalizedUrl, media, run.signal);
    activeWallpaper = { url: normalizedUrl, media, promise, scope, run };
    void promise.catch((error) => {
        if (scope.isCurrent(run) && !isAbortError(error)) errorHandler.warn(WALLPAPER_READINESS_MODULE_ID, 'Active wallpaper preload failed', ensureError(error));
    });
    return promise;
};

const clearActiveWallpaperReadiness = (): void => {
    const wallpaper = activeWallpaper;
    activeWallpaper = null;
    wallpaper?.scope.abort('wallpaper-readiness-released');
    if (fadeTimer !== null) clearTimeout(fadeTimer);
    fadeTimer = null;
};

const restartVisibleWallpaperFadeIn = (): void => {
    const body = document.body;
    if (!(body instanceof HTMLBodyElement) || !body.classList.contains('has-wallpaper')) {
        return;
    }
    body.classList.remove('has-wallpaper');
    body.classList.remove('wallpaper-ready');
    void body.offsetWidth;
    body.classList.add('has-wallpaper');
    const wallpaper = activeWallpaper;
    if (fadeTimer !== null) clearTimeout(fadeTimer);
    fadeTimer = setTimeout(
        () => {
            fadeTimer = null;
            if (activeWallpaper !== wallpaper || !body.isConnected) return;
            body.classList.add('wallpaper-ready');
        },
        scaleAnimationDurationMs(600, body)
    );
};

const clearWallpaperCache = (): void => {
    removeStorageKey('localStorage', WALLPAPER_BROWSER_CACHE_KEY);
    clearActiveWallpaperReadiness();
};

const waitForActiveWallpaperReadiness = async (): Promise<void> => {
    const deadline = monotonicMs() + WALLPAPER_READINESS_TIMEOUT_MS;
    while (activeWallpaper !== null) {
        const wallpaper = activeWallpaper;
        try {
            const remainingMs = deadline - monotonicMs();
            if (remainingMs <= 0) throw new Error('Wallpaper readiness timed out');
            await withTimeout(wallpaper.promise, { timeoutMs: remainingMs, timeoutMessage: 'Wallpaper readiness timed out' });
            if (activeWallpaper !== wallpaper) continue;
            await sleepMsAbortable(wallpaper.run.signal, CONTENT_CHECK_DELAY_MS);
            await awaitPresentationFrame(wallpaper.run.signal, 'Wallpaper presentation aborted.');
            if (activeWallpaper === wallpaper) return;
        } catch (error) {
            if (activeWallpaper !== wallpaper) continue;
            const runtimeError = ensureError(error);
            errorHandler.warn(WALLPAPER_READINESS_MODULE_ID, 'Wallpaper readiness failed before preloader finalization', runtimeError);
            clearWallpaperCache();
            clearRootEarlyWallpaperState();
            return;
        }
    }
};

const writeWallpaperCache = (url: string, overlay: number, media: WallpaperMedia): void => {
    const normalizedUrl = url.trim();
    if (!normalizedUrl) {
        throw new Error('Wallpaper cache requires a non-empty URL');
    }
    const value: JsonValue = {
        url: normalizedUrl,
        media,
        overlay: normalizeOverlayValue(overlay),
        timestamp: Date.now()
    };
    writeStorageJson('localStorage', WALLPAPER_BROWSER_CACHE_KEY, value);
};

const startCachedWallpaperReadiness = (): void => {
    let cached: CachedWallpaperRecord | null = null;
    try {
        cached = readCachedWallpaperRecord();
    } catch (error) {
        errorHandler.warn(WALLPAPER_READINESS_MODULE_ID, 'Failed to read cached wallpaper', ensureError(error));
        clearWallpaperCache();
        clearRootEarlyWallpaperState();
        return;
    }
    if (!cached) {
        clearRootEarlyWallpaperState();
        return;
    }
    const promise = setActiveWallpaperReadiness(cached.url, cached.media);
    void promise
        .then(() => {
            if (activeWallpaper?.promise !== promise) return;
            setRootEarlyWallpaperReady();
        })
        .catch((error) => {
            if (activeWallpaper?.promise !== promise || isAbortError(error)) return;
            errorHandler.warn(WALLPAPER_READINESS_MODULE_ID, 'Cached wallpaper failed to load', ensureError(error));
            clearWallpaperCache();
            clearRootEarlyWallpaperState();
        });
};

export { clearActiveWallpaperReadiness, clearWallpaperCache, restartVisibleWallpaperFadeIn, setActiveWallpaperReadiness, startCachedWallpaperReadiness, waitForActiveWallpaperReadiness, writeWallpaperCache };
