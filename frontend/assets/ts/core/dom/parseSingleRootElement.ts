/* SoAI - Shared DOM parse single root element [frontend/assets/ts/core/dom/parseSingleRootElement.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createHtmlFragment } from '@core/dom/html.ts';
import type { TrustedHtml } from '@core/security/public.ts';

const ELEMENT_NODE_TYPE = 1;
const TEXT_NODE_TYPE = 3;
const COMMENT_NODE_TYPE = 8;

interface SingleRootMarkup {
    readonly documentRef: Document;
    readonly html: TrustedHtml;
    readonly context?: Element | Document;
}

const parseSingleRootElement = ({ documentRef, html, context = documentRef }: SingleRootMarkup): HTMLElement | null => {
    const fragment = createHtmlFragment({ documentRef, html: html.html, context });
    const elements = Array.from(fragment.children);
    if (elements.length !== 1) {
        return null;
    }
    for (const child of fragment.childNodes) {
        if (child.nodeType === TEXT_NODE_TYPE && child.textContent !== null && child.textContent.trim()) {
            return null;
        }
        if (child.nodeType !== ELEMENT_NODE_TYPE && child.nodeType !== TEXT_NODE_TYPE && child.nodeType !== COMMENT_NODE_TYPE) {
            return null;
        }
    }
    const node = elements[0];
    return node instanceof HTMLElement ? node : null;
};

const requireSingleRootElement = (markup: SingleRootMarkup): HTMLElement => {
    const node = parseSingleRootElement(markup);
    if (node === null) throw new TypeError('Markup must render exactly one HTML element');
    return node;
};

export { parseSingleRootElement, requireSingleRootElement };
