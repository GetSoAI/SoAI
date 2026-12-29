/* SoAI - Inline tool video playback and object URL ownership [frontend/assets/ts/features/chat/message/inlineToolVideoPlayback.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { decodeBase64Bytes } from '@core/primitives/base64.ts';

const VIDEO_PREVIEW_SELECTOR = 'video[data-tool-video-base64][data-tool-video-content-type]';
const playbackByDocument = new WeakMap<Document, { urls: Map<HTMLVideoElement, string>; observer: MutationObserver }>();

const bindInlineToolVideoPlayback = (root: HTMLElement): void => {
    const documentRef = root.ownerDocument;
    for (const candidate of dom.resolveAll(VIDEO_PREVIEW_SELECTOR, root)) {
        if (!(candidate instanceof HTMLVideoElement) || !candidate.isConnected || candidate.hasAttribute('src')) continue;
        const payload = candidate.dataset['toolVideoBase64'];
        const mimeType = candidate.dataset['toolVideoContentType'];
        if (!payload || payload.length % 4 !== 0 || !/^[A-Za-z0-9+/]+={0,2}$/u.test(payload) || !mimeType || !/^video\/[\w.+-]+$/u.test(mimeType)) continue;
        const bytes = decodeBase64Bytes(payload);
        if (bytes.length === 0) continue;
        const url = URL.createObjectURL(new Blob([Uint8Array.from(bytes)], { type: mimeType }));
        let playback = playbackByDocument.get(documentRef);
        if (playback === undefined) {
            const urls = new Map<HTMLVideoElement, string>();
            const observer = new MutationObserver((mutations, currentObserver) => {
                if (!mutations.some((mutation) => mutation.removedNodes.length > 0)) return;
                for (const [video, source] of urls) {
                    if (video.isConnected) continue;
                    video.pause();
                    video.removeAttribute('src');
                    URL.revokeObjectURL(source);
                    urls.delete(video);
                }
                if (urls.size > 0) return;
                currentObserver.disconnect();
                playbackByDocument.delete(documentRef);
            });
            observer.observe(documentRef, { childList: true, subtree: true });
            playback = { urls, observer };
            playbackByDocument.set(documentRef, playback);
        }
        playback.urls.set(candidate, url);
        candidate.src = url;
    }
};

export { bindInlineToolVideoPlayback };
