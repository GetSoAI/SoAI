/* SoAI - Shared UI media error banner [frontend/assets/ts/core/ui/modals/contentpreview/mediaErrorBanner.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';

const createMediaErrorBanner = (surface: HTMLElement): HTMLElement => {
    const documentRef = surface.ownerDocument;
    const banner = documentRef.createElement('div');
    banner.className = 'content-preview-media-error u-hidden';
    banner.setAttribute('role', 'alert');
    banner.setAttribute('aria-live', 'polite');
    banner.setAttribute('aria-hidden', 'true');
    const title = documentRef.createElement('div');
    title.className = 'content-preview-media-error-title';
    title.textContent = i18n.t('contentPreview.errors.loadFailedTitle');
    const message = documentRef.createElement('div');
    message.className = 'content-preview-media-error-message';
    message.textContent = i18n.t('contentPreview.errors.loadFailedMessage');
    banner.appendChild(title);
    banner.appendChild(message);
    surface.appendChild(banner);
    return banner;
};

const createMediaPreviewSurface = (element: HTMLElement): HTMLDivElement => {
    const surface = element.ownerDocument.createElement('div');
    surface.className = 'content-preview-media-surface';
    surface.appendChild(element);
    return surface;
};

const showMediaError = (banner: HTMLElement): void => {
    banner.classList.remove('u-hidden');
    banner.setAttribute('aria-hidden', 'false');
};

const hideMediaError = (banner: HTMLElement): void => {
    banner.classList.add('u-hidden');
    banner.setAttribute('aria-hidden', 'true');
};

const wireMediaErrorBannerForMediaElement = (element: HTMLMediaElement, banner: HTMLElement): (() => void) => {
    const onLoaded = (): void => hideMediaError(banner);
    const onError = (): void => showMediaError(banner);
    element.addEventListener('loadeddata', onLoaded);
    element.addEventListener('error', onError);
    if (element.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
        hideMediaError(banner);
    }
    return (): void => {
        element.removeEventListener('loadeddata', onLoaded);
        element.removeEventListener('error', onError);
    };
};

const wireMediaErrorBannerForIframe = (iframe: HTMLIFrameElement, banner: HTMLElement, type: 'pdf' | 'embed'): (() => void) => {
    let blocked = false;
    const onViolation = (event: SecurityPolicyViolationEvent): void => {
        if (event.effectiveDirective === 'frame-src' && event.blockedURI === iframe.src && event.disposition !== 'report') {
            blocked = true;
            showMediaError(banner);
        }
    };
    const onLoad = (): void => {
        if (type === 'embed' && !blocked) hideMediaError(banner);
    };
    const onError = (): void => showMediaError(banner);
    iframe.ownerDocument.addEventListener('securitypolicyviolation', onViolation);
    iframe.addEventListener('load', onLoad);
    iframe.addEventListener('error', onError);
    return (): void => {
        iframe.ownerDocument.removeEventListener('securitypolicyviolation', onViolation);
        iframe.removeEventListener('load', onLoad);
        iframe.removeEventListener('error', onError);
    };
};

export { createMediaErrorBanner, createMediaPreviewSurface, hideMediaError, showMediaError, wireMediaErrorBannerForIframe, wireMediaErrorBannerForMediaElement };
