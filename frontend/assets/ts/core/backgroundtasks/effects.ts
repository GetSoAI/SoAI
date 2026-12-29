/* SoAI - Shared background tasks effects [frontend/assets/ts/core/backgroundtasks/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { isHTMLElement } from '@core/typeGuards.ts';
import { PAGE_CLASS_PREFIX, SOLID_BACKGROUND_STYLE_ID, WALLPAPER_LAYER_CLASS } from '@core/backgroundtasks/constants.ts';
import { getCspNonce } from '@core/security/cspNonce.ts';
import { isPresentedWallpaperLayer, presentWallpaperMedia, resolveWallpaperLayer, resolveWallpaperLayers, retireWallpaperLayers, type WallpaperLayerStage } from '@core/backgroundtasks/wallpaperLayerStage.ts';
import { syncWallpaperVideoPlayback, type WallpaperMedia } from '@core/theme/wallpaperMedia.ts';

const resolveStyleElement = (selector: string): HTMLStyleElement | null => {
    const element = dom.resolve(selector);
    return element instanceof HTMLStyleElement ? element : null;
};

const requireBody = (): HTMLElement => {
    const body = dom.resolve('body');
    if (!isHTMLElement(body)) {
        throw new Error('Document body is unavailable');
    }
    return body;
};

const resolveAppWallpaperStage = (): WallpaperLayerStage => ({ container: requireBody(), layerClass: WALLPAPER_LAYER_CLASS });

const requireHead = (): HTMLElement => {
    const head = dom.resolve('head');
    if (!isHTMLElement(head)) {
        throw new Error('Document head is unavailable');
    }
    return head;
};

const requireMainContainer = (): HTMLElement => {
    const container = dom.resolve('#main-content');
    if (!isHTMLElement(container)) {
        throw new Error('Main content container is unavailable');
    }
    return container;
};

const clearBackgroundClasses = (body: HTMLElement): void => {
    dom.removeClass(body, 'has-wallpaper');
    dom.removeClass(body, 'wallpaper-ready');
    dom.removeClass(body, 'has-solid-background');
    dom.removeClass(body, 'solid-background-ready');
};

const updateBodyRouteClass = (body: HTMLElement, route: string): void => {
    const toRemove: string[] = [];
    const classes = dom.getClasses(body);
    classes.forEach((cls: string) => {
        if (cls.startsWith(PAGE_CLASS_PREFIX)) {
            toRemove.push(cls);
        }
    });
    toRemove.forEach((cls) => dom.removeClass(body, cls));

    if (route) {
        dom.addClass(body, `${PAGE_CLASS_PREFIX}${route}`);
    }
};

const syncWallpaperLayerPlayback = (): void => {
    const layer = resolveWallpaperLayer(resolveAppWallpaperStage());
    if (!(layer instanceof HTMLVideoElement)) {
        return;
    }
    if (!dom.hasClass(requireBody(), 'has-wallpaper')) {
        layer.pause();
        return;
    }
    syncWallpaperVideoPlayback(layer);
};

const applyWallpaperMedia = async (url: string, media: WallpaperMedia, signal: AbortSignal): Promise<void> => {
    const stage = resolveAppWallpaperStage();
    if (!isPresentedWallpaperLayer(resolveWallpaperLayer(stage), url, media)) {
        await presentWallpaperMedia(stage, url, media, signal);
    }
    syncWallpaperLayerPlayback();
};

const applyWallpaperOverlay = (overlay: number): void => {
    const body = requireBody();
    const opacity = overlay / 100;
    body.style.setProperty('--wallpaper-overlay-opacity', String(opacity));
};

const applySolidBackgroundCSS = (color: string): void => {
    let styleElement: HTMLStyleElement | null = resolveStyleElement(`#${SOLID_BACKGROUND_STYLE_ID}`);
    const nonce = getCspNonce();

    if (styleElement && nonce && styleElement.nonce !== nonce) {
        styleElement.remove();
        styleElement = null;
    }

    if (!styleElement) {
        const created = dom.create('style', {
            id: SOLID_BACKGROUND_STYLE_ID
        });
        if (!(created instanceof HTMLStyleElement)) {
            throw new Error('Solid background style element must be an HTMLStyleElement');
        }
        if (nonce) {
            created.nonce = nonce;
        }
        styleElement = created;
        dom.appendChild(requireHead(), created);
    }

    styleElement.textContent = `
            body::before {
                background-color: ${color};
            }
        `;
    styleElement.dataset['appliedUrl'] = color;
};

const removeWallpaperStyles = (): void => {
    retireWallpaperLayers(resolveWallpaperLayers(resolveAppWallpaperStage()));

    const solidBgStyle = resolveStyleElement(`#${SOLID_BACKGROUND_STYLE_ID}`);
    if (solidBgStyle) {
        solidBgStyle.remove();
    }
};
const getMainContainer = (): HTMLElement => requireMainContainer();
export { applySolidBackgroundCSS, applyWallpaperMedia, applyWallpaperOverlay, clearBackgroundClasses, getMainContainer, removeWallpaperStyles, requireBody, requireMainContainer, requireHead, syncWallpaperLayerPlayback, updateBodyRouteClass };
