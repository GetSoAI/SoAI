/* SoAI - Sandboxed HTML preview document [frontend/assets/ts/core/security/htmlPreviewDocument.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getCspNonce } from '@core/security/cspNonce.ts';
import { DISALLOWED_ELEMENTS, getSecurityPurifierFromDocument } from '@core/security/domPurifySecurity.ts';
import { dom } from '@core/dom/dom.ts';
import { serializeElementToHtml } from '@core/dom/html.ts';

const PREVIEW_POLICY = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'";
const HTML_NAMESPACE = 'http://www.w3.org/1999/xhtml';

const createHtmlPreviewFrame = (documentRef: Document, source: string): HTMLIFrameElement => {
    const purifier = getSecurityPurifierFromDocument(documentRef);
    if (!purifier?.isSupported) throw new Error('HTML preview needs an available sanitizer');
    const root = purifier.sanitize(source, {
        WHOLE_DOCUMENT: true,
        RETURN_DOM: true,
        USE_PROFILES: { html: true, svg: true, svgFilters: true },
        FORBID_TAGS: [...DISALLOWED_ELEMENTS, 'foreignobject', 'template', 'animate', 'animatemotion', 'animatetransform', 'set'],
        FORBID_ATTR: ['action', 'autofocus', 'download', 'formaction', 'nonce', 'ping', 'poster', 'srcset', 'target']
    });
    if (!(root instanceof Element)) throw new Error('HTML sanitizer did not provide a document');
    const head = dom.resolve('head', root);
    const body = dom.resolve('body', root);
    if (!head || !body || (!body.childElementCount && !body.textContent?.trim())) throw new Error('HTML preview has no page content');
    for (const element of dom.resolveAll('[href], [xlink\\:href], [src]', root)) {
        const isImage = element.namespaceURI === HTML_NAMESPACE && element.localName === 'img';
        if (!isImage || !/^data:image\//i.test(element.getAttribute('src') ?? '')) element.removeAttribute('src');
        for (const attribute of ['href', 'xlink:href']) {
            const reference = element.getAttribute(attribute);
            if (reference !== null && (element.namespaceURI === HTML_NAMESPACE || element.localName === 'a' || !reference.startsWith('#'))) element.removeAttribute(attribute);
        }
    }
    const nonce = getCspNonce({ document: documentRef });
    if (nonce) for (const style of dom.resolveAll('style', root)) style.setAttribute('nonce', nonce);
    const policy = root.ownerDocument.createElement('meta');
    policy.httpEquiv = 'Content-Security-Policy';
    policy.content = PREVIEW_POLICY;
    head.prepend(policy);
    const frame = documentRef.createElement('iframe');
    frame.setAttribute('sandbox', 'allow-same-origin');
    frame.referrerPolicy = 'no-referrer';
    frame.srcdoc = '<!doctype html>' + serializeElementToHtml(root);
    return frame;
};

export { createHtmlPreviewFrame };
