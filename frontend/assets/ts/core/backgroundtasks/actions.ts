/* SoAI - Shared background tasks actions [frontend/assets/ts/core/backgroundtasks/actions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { startPollingLoop } from '@core/concurrency/pollingLoop.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { dom } from '@core/dom/dom.ts';
import { onFocusedNavigation, type NavigationEventHandler } from '@core/navigationEvents.ts';
import { requireRouter } from '@core/routing/router/routerRuntime.ts';
import { isBoolean, isObject, isString } from '@core/typeGuards.ts';
import { getWebSocketClient } from '@core/websocketclient/service.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError, throwIfAborted } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { CONTENT_CHECK_DELAY_MS, CONTENT_CHECK_INITIAL_DELAY_MS, MAX_CONTENT_ATTEMPTS } from '@core/backgroundtasks/constants.ts';
import { resolveAuthManager, resolveStorage } from '@core/backgroundtasks/adapters.ts';
import { applySolidBackgroundCSS, applyWallpaperMedia, applyWallpaperOverlay, clearBackgroundClasses, getMainContainer, removeWallpaperStyles, requireBody, syncWallpaperLayerPlayback, updateBodyRouteClass } from '@core/backgroundtasks/effects.ts';
import { hasLoadableContent, isValidCssColor, normalizeOverlayValue, normalizeRoute } from '@core/backgroundtasks/state.ts';
import { clearActiveWallpaperReadiness, clearWallpaperCache, setActiveWallpaperReadiness, writeWallpaperCache } from '@core/backgroundtasks/wallpaperReadiness.ts';
import type { BackgroundTasksInitializationOptions, BackgroundTasksRuntime } from '@core/backgroundtasks/internalContracts.ts';
import type { BackgroundRoute } from '@core/backgroundtasks/types.ts';
import { resolveDefaultWallpaperUrl } from '@core/theme/defaultWallpapers.ts';
import { bindWallpaperVideoPlaybackPolicy, resolveWallpaperMedia, type WallpaperMedia } from '@core/theme/wallpaperMedia.ts';
const clearAllTimers = (service: BackgroundTasksRuntime): void => {
    service.contentReadiness?.stop('background-presentation-cancelled');
    service.contentReadiness = null;
    if (service.animationTimerId !== null) clearTimeout(service.animationTimerId);
    service.animationTimerId = null;
};
const createNavigationHandler = (service: BackgroundTasksRuntime): NavigationEventHandler => {
    const router = requireRouter();
    return (detail): void => {
        const route = detail?.['route'] ?? router.getCurrentRoute();
        applyBackgroundRoute(service, route);
    };
};
const initializeBackgroundTasks = async (service: BackgroundTasksRuntime, { force = false, signal }: BackgroundTasksInitializationOptions = {}): Promise<void> => {
    if (service.initialized && !force) {
        return;
    }
    if (force) {
        service.initialized = false;
        service.animationShown = false;
    }
    await detectWallpaper(service, signal);
    if (signal?.aborted) {
        return;
    }
    service.initialized = true;
    if (!service.navigationUnsubscribe) {
        service.navigationUnsubscribe = onFocusedNavigation(createNavigationHandler(service));
    }
};
const activateWallpaper = (service: BackgroundTasksRuntime, url: string, media: WallpaperMedia): void => {
    service.selection = { type: 'wallpaper', url, media };
    terminateHandledPromise(setActiveWallpaperReadiness(url, media));
    clearAllTimers(service);
};
const detectWallpaper = async (service: BackgroundTasksRuntime, signal?: AbortSignal): Promise<void> => {
    throwIfAborted(signal);
    const auth = resolveAuthManager();
    if (!auth.isAuthenticated) {
        disableBackground(service);
        return;
    }
    let snapshot;
    try {
        snapshot = await getWebSocketClient().requestSnapshot('webui.wallpaper.status', null, { signal, timeoutMs: 3500 });
    } catch (error) {
        const runtimeError = ensureError(error);
        throwIfAborted(signal);
        if (isAbortError(runtimeError)) {
            throw runtimeError;
        }
        errorHandler.debug('BackgroundTasks', 'Wallpaper status snapshot unavailable', runtimeError);
        disableBackground(service);
        return;
    }
    throwIfAborted(signal);
    const response = snapshot?.data;
    if (!response || !isObject(response)) {
        disableBackground(service);
        return;
    }
    if (!isBoolean(response['exists'])) {
        disableBackground(service);
        return;
    }
    if (response['exists']) {
        const url = response['url'];
        if (!isString(url) || !url.trim()) {
            throw new Error('Wallpaper status must include url');
        }
        const metadata = response['metadata'];
        const mimeType = isObject(metadata) ? metadata['type'] : null;
        activateWallpaper(service, url.trim(), resolveWallpaperMedia(isString(mimeType) ? mimeType : null));
        return;
    }
    const storage = resolveStorage();
    const defaultWallpaper = storage.getDefaultWallpaper();
    if (defaultWallpaper !== null) {
        activateWallpaper(service, resolveDefaultWallpaperUrl(defaultWallpaper), 'image');
        return;
    }
    clearWallpaperCache();
    const solidColor = storage.getSolidBackground();
    if (isString(solidColor) && solidColor.trim()) {
        service.selection = { type: 'solid', color: solidColor.trim() };
        clearAllTimers(service);
        return;
    }
    disableBackground(service);
};
const refreshBackgroundTasks = async (service: BackgroundTasksRuntime, signal?: AbortSignal): Promise<void> => {
    await detectWallpaper(service, signal);
    throwIfAborted(signal);
    const router = requireRouter();
    applyBackgroundRoute(service, router.getCurrentRoute());
};
const applyBackgroundRoute = (service: BackgroundTasksRuntime, route: BackgroundRoute | undefined): void => {
    clearAllTimers(service);
    const body = requireBody();
    const normalized = normalizeRoute(route);
    updateBodyRouteClass(body, normalized);
    if (service.selection.type === 'none') {
        disableBackground(service);
        return;
    }
    if (service.excludedRoutes.has(normalized)) {
        clearActiveWallpaperReadiness();
        clearBackgroundClasses(body);
        return;
    }
    waitForContentAndApplyBackground(service);
};
const hasContent = (): boolean => {
    const container = getMainContainer();
    return hasLoadableContent(container);
};
const waitForContentAndApplyBackground = (service: BackgroundTasksRuntime): void => {
    const selection = service.selection;
    if (selection.type === 'none') return;
    const initiallyReady = hasContent();
    let attempts = 0;
    service.contentReadiness = startPollingLoop({
        label: 'Background content readiness',
        initialDelayMs: initiallyReady ? CONTENT_CHECK_DELAY_MS : CONTENT_CHECK_INITIAL_DELAY_MS,
        intervalMs: CONTENT_CHECK_DELAY_MS,
        run: async ({ signal }) => {
            attempts += 1;
            if (!initiallyReady && !hasContent() && attempts < MAX_CONTENT_ATTEMPTS) return 'continue';
            if (selection.type === 'wallpaper') await applyWallpaperStyles(service, signal);
            else applySolidBackgroundStyles(service);
            const body = requireBody();
            const activeClass = selection.type === 'wallpaper' ? 'has-wallpaper' : 'has-solid-background';
            const readyClass = selection.type === 'wallpaper' ? 'wallpaper-ready' : 'solid-background-ready';
            const outgoingClass = selection.type === 'wallpaper' ? 'has-solid-background' : 'has-wallpaper';
            const outgoingReadyClass = selection.type === 'wallpaper' ? 'solid-background-ready' : 'wallpaper-ready';
            if (!service.animationShown) {
                service.animationShown = true;
                clearBackgroundClasses(body);
                dom.addClass(body, activeClass);
                service.animationTimerId = setTimeout(
                    () => {
                        service.animationTimerId = null;
                        dom.addClass(body, readyClass);
                    },
                    scaleAnimationDurationMs(300, body)
                );
            } else {
                dom.removeClass(body, outgoingClass);
                dom.removeClass(body, outgoingReadyClass);
                dom.addClass(body, activeClass);
                dom.addClass(body, readyClass);
            }
            return 'stop';
        },
        onError: (error) => {
            errorHandler.warn('BackgroundTasks', 'Background presentation failed', error);
            return 'stop';
        }
    });
};
const applyWallpaperStyles = async (service: BackgroundTasksRuntime, signal: AbortSignal): Promise<void> => {
    if (service.selection.type !== 'wallpaper' || !service.selection.url.trim()) {
        throw new Error('Wallpaper URL is not set');
    }
    const url = service.selection.url.trim();
    const media = service.selection.media;
    await applyWallpaperMedia(url, media, signal);
    if (media === 'video') service.releasePlaybackPolicy ??= bindWallpaperVideoPlaybackPolicy(syncWallpaperLayerPlayback);
    else releasePlaybackPolicy(service);
    const storage = resolveStorage();
    const overlay = normalizeOverlayValue(storage.getWallpaperOverlay());
    applyWallpaperOverlay(overlay);
    writeWallpaperCache(url, overlay, media);
};
const releasePlaybackPolicy = (service: BackgroundTasksRuntime): void => {
    service.releasePlaybackPolicy?.();
    service.releasePlaybackPolicy = null;
};
const applySolidBackgroundStyles = (service: BackgroundTasksRuntime): void => {
    if (service.selection.type !== 'solid' || !service.selection.color.trim()) {
        return;
    }
    const color = service.selection.color.trim();
    if (!isValidCssColor(color)) {
        return;
    }
    applySolidBackgroundCSS(color);
};
const resetBackgroundState = (service: BackgroundTasksRuntime): void => {
    clearAllTimers(service);
    service.selection = { type: 'none' };
    releasePlaybackPolicy(service);
    const body = requireBody();
    clearBackgroundClasses(body);
    removeWallpaperStyles();
};
const disableBackground = (service: BackgroundTasksRuntime): void => {
    resetBackgroundState(service);
    clearActiveWallpaperReadiness();
};
export { applyBackgroundRoute, applySolidBackgroundStyles, applyWallpaperStyles, clearAllTimers, disableBackground, detectWallpaper, initializeBackgroundTasks, refreshBackgroundTasks, resetBackgroundState };
