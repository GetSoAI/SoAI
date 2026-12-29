/* SoAI - Framed content preview lifecycle [frontend/assets/ts/core/ui/modals/contentpreview/framedMediaViewer.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createAbortScope } from '@core/api/abortScope.ts';
import { probeFetch } from '@core/api/probeFetch.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isFileBrowserPdfPreviewMimeType } from '@core/fileexplorerbrowser/mediaClassification.ts';
import { showMediaError, createMediaErrorBanner, createMediaPreviewSurface, wireMediaErrorBannerForIframe } from '@core/ui/modals/contentpreview/mediaErrorBanner.ts';
import { createContentPreviewSourceReferenceStrip } from '@core/ui/modals/contentpreview/sourceReference.ts';
import type { ContentPreviewSourceReference } from '@core/ui/modals/contentpreview/types.ts';

const isInlinePdfResponse = (response: Response): boolean => {
    if (response.status !== 200 && response.status !== 206) return false;
    if (!isFileBrowserPdfPreviewMimeType(response.headers.get('Content-Type') ?? '')) return false;
    const disposition = response.headers.get('Content-Disposition')?.split(';')[0]?.trim().toLowerCase();
    if (disposition !== 'inline') return false;
    const ancestors = response.headers
        .get('Content-Security-Policy')
        ?.split(/[;,]/)
        .filter((directive) => /^\s*frame-ancestors\b/i.test(directive));
    return ancestors !== undefined && ancestors.length > 0 && ancestors.every((directive) => /^\s*frame-ancestors\s+'self'\s*$/i.test(directive));
};

const loadPdf = async (iframe: HTMLIFrameElement, banner: HTMLElement, sourceUrl: string, signal: AbortSignal): Promise<void> => {
    const scope = createAbortScope(signal, 30000);
    try {
        const response = await probeFetch(sourceUrl, { signal: scope.signal, credentials: 'same-origin', firstByteOnly: true });
        await response.body?.cancel();
        if (signal.aborted) return;
        if (scope.timeoutTriggered || !isInlinePdfResponse(response)) {
            showMediaError(banner);
            return;
        }
        iframe.src = sourceUrl;
    } finally {
        scope.cleanup();
    }
};

const mountFramedMedia = (host: HTMLElement, iframe: HTMLIFrameElement, sourceReference: ContentPreviewSourceReference | null, sourceUrl: string, type: 'pdf' | 'embed'): (() => void) => {
    const documentRef = host.ownerDocument;
    const wrapper = documentRef.createElement('div');
    wrapper.className = 'content-preview-embed';
    const surface = createMediaPreviewSurface(iframe);
    const banner = createMediaErrorBanner(surface);
    wrapper.appendChild(surface);
    const strip = createContentPreviewSourceReferenceStrip(documentRef, sourceReference);
    if (strip) wrapper.appendChild(strip);
    const controller = new AbortController();
    const disposeBanner = wireMediaErrorBannerForIframe(iframe, banner, type);
    try {
        if (type === 'embed') iframe.src = sourceUrl;
        host.appendChild(wrapper);
        if (type === 'pdf') {
            void loadPdf(iframe, banner, sourceUrl, controller.signal).catch((error) => {
                if (controller.signal.aborted) return;
                showMediaError(banner);
                errorHandler.debug('ContentPreview', 'PDF response check failed', ensureError(error));
            });
        }
    } catch (error) {
        disposeBanner();
        wrapper.remove();
        throw error;
    }
    return () => {
        controller.abort();
        disposeBanner();
        wrapper.remove();
    };
};

export { mountFramedMedia };
