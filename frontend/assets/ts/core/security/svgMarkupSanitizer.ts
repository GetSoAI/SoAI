/* SoAI - Shared security SVG markup sanitizer [frontend/assets/ts/core/security/svgMarkupSanitizer.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireDocument } from '@core/environment/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { escapeHtml, sanitizeText } from '@core/security/textSanitizer.ts';
import { getSecurityPurifierFromDocument, DISALLOWED_ELEMENTS } from '@core/security/domPurifySecurity.ts';
import { encodeBase64Bytes } from '@core/primitives/base64.ts';
import { isString } from '@core/typeGuards.ts';

let hasWarnedMissingDocumentForSanitizeSvg = false;

const STANDALONE_SVG_REGEX = new RegExp('^\\s*<' + 'svg[\\s>]', 'i');
const isStandaloneSvgMarkup = (markup: string): boolean => STANDALONE_SVG_REGEX.test(markup);

const MAX_SVG_IMAGE_ELEMENTS = 10_000;

const requireSvgImageReferenceBounds = (root: SVGSVGElement): void => {
    const elements = [root, ...Array.from(root.getElementsByTagName('*'))];
    if (elements.length > MAX_SVG_IMAGE_ELEMENTS) throw new RangeError('SVG image exceeds the element limit');
    const identifiedElements = new Map<string, Element>();
    for (const element of elements) {
        const identifier = element.getAttribute('id');
        if (identifier && !identifiedElements.has(identifier)) identifiedElements.set(identifier, element);
    }
    const references = new Map<Element, Element>();
    for (const reference of Array.from(root.getElementsByTagName('use'))) {
        const targets = [reference.getAttribute('href'), reference.getAttributeNS('http://www.w3.org/1999/xlink', 'href')].filter(isString);
        const preferredTarget = targets[0];
        if (preferredTarget === undefined || targets.some((target) => !target.startsWith('#') || target.length === 1)) throw new Error('SVG image references must identify a local fragment');
        const target = identifiedElements.get(decodeURIComponent(preferredTarget.slice(1)));
        if (target) references.set(reference, target);
    }
    const pending: Element[] = [root];
    for (const element of pending) {
        const children = Array.from(element.children);
        const target = references.get(element);
        if (target) children.push(target);
        if (pending.length + children.length > MAX_SVG_IMAGE_ELEMENTS) throw new RangeError('SVG image references exceed the element limit');
        pending.push(...children);
    }
};

const sanitizeSvgMarkup = (markup: string, type: 'inline' | 'image'): string => {
    if (!markup) {
        if (type === 'image') throw new Error('SVG image preparation requires SVG markup');
        return '';
    }

    if (!isStandaloneSvgMarkup(markup)) {
        throw new Error('sanitizeSvg requires standalone svg markup');
    }

    let doc: Document | null = null;
    try {
        doc = requireDocument();
    } catch (error) {
        const failure = ensureError(error);
        if (type === 'image') throw failure;
        if (!hasWarnedMissingDocumentForSanitizeSvg) {
            hasWarnedMissingDocumentForSanitizeSvg = true;
            errorHandler.warn('Security', 'sanitizeSvg called without Document; returning escaped markup', failure);
        }
        doc = null;
    }
    if (!doc) {
        return escapeHtml(markup);
    }

    const purify = getSecurityPurifierFromDocument(doc);
    if (!purify) {
        if (type === 'image') throw new Error('SVG image preparation requires a security purifier');
        return escapeHtml(markup);
    }

    const forbidTags = [...Array.from(DISALLOWED_ELEMENTS), 'foreignobject'];
    const config = {
        USE_PROFILES: { svg: true, svgFilters: true },
        FORBID_TAGS: forbidTags,
        ADD_TAGS: ['style'],
        ADD_ATTR: ['nonce']
    };

    if (type === 'inline') return purify.sanitize(markup, config);
    const sanitized = purify.sanitize(markup, { ...config, ADD_TAGS: [...config.ADD_TAGS, 'use'], RETURN_DOM_FRAGMENT: true });
    const root = sanitized?.firstElementChild;
    if (!(root instanceof SVGSVGElement)) throw new Error('SVG image preparation requires an SVG root');
    requireSvgImageReferenceBounds(root);
    return new XMLSerializer().serializeToString(root);
};

const sanitizeSvg = <T>(value?: T): string => {
    const markup = sanitizeText(value, { trim: false });
    return sanitizeSvgMarkup(markup, 'inline');
};

const createSvgImageSource = (markup: string): string => `data:image/svg+xml;base64,${encodeBase64Bytes(new TextEncoder().encode(sanitizeSvgMarkup(markup, 'image')))}`;

export { createSvgImageSource, MAX_SVG_IMAGE_ELEMENTS, sanitizeSvg };
