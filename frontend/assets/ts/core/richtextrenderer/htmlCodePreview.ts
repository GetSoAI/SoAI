/* SoAI - HTML code preview frame lifecycle [frontend/assets/ts/core/richtextrenderer/htmlCodePreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createHtmlPreviewFrame } from '@core/security/htmlPreviewDocument.ts';
import { resolveClosestModalId } from '@core/modals/modalhost/guards.ts';
import { requireModalPresenter } from '@core/modals/modalPresenter.ts';
import { i18n } from '@core/i18n/index.ts';

const createHtmlCodePreview = (pre: HTMLPreElement, source: string, timeoutMs: number, ready: () => void, unavailable: () => void): { frame: HTMLIFrameElement; captureScroll: () => void; dispose: () => void } => {
    const frame = createHtmlPreviewFrame(pre.ownerDocument, source);
    frame.className = 'html-code-preview-frame';
    frame.title = i18n.t('syntaxHighlighter.languages.html');
    frame.tabIndex = 0;
    frame.hidden = true;

    let previewEvents: AbortController | null = null;
    let scrollLeft = 0;
    let scrollTop = 0;
    const timeout = setTimeout(unavailable, timeoutMs);

    frame.onload = () => {
        if (!frame.isConnected || frame.parentElement !== pre) return;
        const previewDocument = frame.contentDocument;
        if (previewDocument?.URL !== 'about:srcdoc') return;
        clearTimeout(timeout);
        previewEvents?.abort();
        previewEvents = new AbortController();
        const signal = previewEvents.signal;
        const scrollingElement = previewDocument.scrollingElement;
        if (scrollingElement) {
            scrollingElement.scrollLeft = scrollLeft;
            scrollingElement.scrollTop = scrollTop;
        }
        previewDocument.addEventListener(
            'keydown',
            (event) => {
                if (event.key !== 'Escape') return;
                const modalId = resolveClosestModalId(pre);
                if (modalId === null) return;
                const presenter = requireModalPresenter();
                if (!presenter.isOpen(modalId)) return;
                event.preventDefault();
                presenter.close(modalId, { reason: 'escape' });
            },
            { signal }
        );
        ready();
    };

    return {
        frame,
        captureScroll: () => {
            if (!frame.isConnected || frame.hidden || frame.contentDocument?.URL !== 'about:srcdoc') return;
            const scrollingElement = frame.contentDocument.scrollingElement;
            if (!scrollingElement) return;
            scrollLeft = scrollingElement.scrollLeft;
            scrollTop = scrollingElement.scrollTop;
        },
        dispose: () => {
            clearTimeout(timeout);
            previewEvents?.abort();
            frame.onload = null;
        }
    };
};

export { createHtmlCodePreview };
