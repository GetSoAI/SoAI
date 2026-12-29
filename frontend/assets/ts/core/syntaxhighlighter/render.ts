/* SoAI - Shared frontend syntax highlighter render [frontend/assets/ts/core/syntaxhighlighter/render.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolve } from '@core/dom/dom.ts';
import { requireDocument } from '@core/environment/public.ts';
import { prepareSvgCodePreview } from '@core/richtextrenderer/svgCodePreview.ts';
import { i18n } from '@core/i18n/index.ts';
import { normalizeLanguageId, prepareCodeBlock } from '@core/syntaxhighlighter/service.ts';
import { disposeLazyCodeSections, mountLazyCodeSections, renderTokens } from '@core/syntaxhighlighter/lazyCodeSections.ts';
import { collectTokens, shouldDeferCodeTokens } from '@core/syntaxhighlighter/tokenization.ts';
import type { HighlightOptions } from '@core/syntaxhighlighter/types.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { isInstanceOf } from '@core/typeGuards.ts';

const renderHighlightedCode = (content: JsonValue | null | undefined, language: JsonValue | null | undefined, codeRecognitionEnabled: boolean, options: HighlightOptions = {}, target?: HTMLPreElement): HTMLPreElement => {
    const { text, defId, grammar, svgPreview, htmlPreview, languageLabel, isPlainText } = prepareCodeBlock(content, language, codeRecognitionEnabled, options.htmlPreview === true);
    const documentRef = requireDocument();
    const pre = documentRef.createElement('pre');
    pre.className = 'code-block';
    pre.dataset['codeHighlighted'] = 'true';
    if (svgPreview) pre.dataset['svgCode'] = 'true';
    else if (htmlPreview) pre.dataset['htmlCode'] = 'true';
    pre.setAttribute('data-language', defId);
    pre.setAttribute('data-language-label', languageLabel);
    pre.setAttribute('data-variant', isPlainText ? 'text' : 'code');
    if (isPlainText) {
        pre.classList.add('code-block-plain');
    }

    if (options?.className) {
        pre.classList.add(options.className);
    }

    const code = documentRef.createElement('code');
    code.className = `code language-${defId}`;
    code.setAttribute('data-language', defId);
    code.setAttribute('data-empty-placeholder', i18n.t('common.placeholders.emptyCodeBlock'));

    if (!grammar || grammar.length === 0 || defId === 'plaintext') {
        code.textContent = text;
    } else {
        const tokens = collectTokens(text, grammar);
        if (shouldDeferCodeTokens(text) && tokens.length > 0) mountLazyCodeSections(target ?? pre, code, text, tokens);
        else code.appendChild(renderTokens(documentRef, text, tokens));
    }

    pre.appendChild(code);

    if (options?.wrap === true) {
        pre.classList.add('code-block-wrap');
    }

    return pre;
};

const highlight = (content: JsonValue | null | undefined, language: JsonValue | null | undefined, codeRecognitionEnabled: boolean, options: HighlightOptions = {}): HTMLPreElement => {
    const pre = renderHighlightedCode(content, language, codeRecognitionEnabled, options);
    prepareSvgCodePreview(pre);
    return pre;
};

const mergeAttributes = (source: Element, target: Element): void => {
    if (!source || !target) {
        return;
    }
    Array.from(source.attributes ?? []).forEach((attr) => {
        const name = attr.name;
        if (name === 'class' || name === 'data-code-highlighted' || name === 'data-language' || name === 'data-language-label') {
            return;
        }
        if (!target.hasAttribute(name)) {
            target.setAttribute(name, attr.value);
        }
    });
    const sourceClasses = Array.from(source.classList ?? []);
    sourceClasses.forEach((cls) => {
        if (!cls || target.classList.contains(cls)) {
            return;
        }
        target.classList.add(cls);
    });
    if (!target.id && source.id) {
        target.id = source.id;
    }
};

const applyHighlightedPreInPlace = (pre: HTMLPreElement, highlighted: HTMLPreElement): HTMLPreElement => {
    const scrollTop = pre.scrollTop;
    const scrollLeft = pre.scrollLeft;
    for (const attr of Array.from(pre.attributes)) {
        if (!highlighted.hasAttribute(attr.name)) {
            pre.removeAttribute(attr.name);
        }
    }
    for (const attr of Array.from(highlighted.attributes)) {
        if (pre.getAttribute(attr.name) !== attr.value) {
            pre.setAttribute(attr.name, attr.value);
        }
    }
    const existingCode = resolve('code', pre);
    const nextCode = highlighted.firstElementChild;
    if (existingCode?.parentElement === pre && nextCode && pre.dataset['htmlCode'] === 'true') existingCode.replaceWith(nextCode);
    else pre.replaceChildren(...Array.from(highlighted.childNodes));
    pre.scrollTop = scrollTop;
    pre.scrollLeft = scrollLeft;
    return pre;
};

const resolvePreElement = (element: Element): HTMLPreElement | null => {
    const htmlPreElementCtor = typeof globalThis === 'object' && globalThis ? globalThis.HTMLPreElement : undefined;
    if (element.nodeName === 'PRE') {
        return isInstanceOf(element, htmlPreElementCtor) ? element : null;
    }
    if (element.nodeName === 'CODE' && element.parentElement?.nodeName === 'PRE') {
        const parent = element.parentElement;
        return parent && isInstanceOf(parent, htmlPreElementCtor) ? parent : null;
    }
    return null;
};

const resolveElementLanguageHint = (pre: HTMLPreElement, code: HTMLElement): string | null => {
    const preLanguage = normalizeLanguageId(pre.getAttribute('data-language'));
    if (preLanguage) {
        return preLanguage;
    }
    const codeLanguage = normalizeLanguageId(code.getAttribute('data-language'));
    if (codeLanguage) {
        return codeLanguage;
    }
    return null;
};

const highlightElement = (element: Element | null, codeRecognitionEnabled: boolean, options: HighlightOptions = {}): HTMLPreElement | null => {
    if (!element) {
        return null;
    }

    const pre = resolvePreElement(element);
    if (!pre) {
        return null;
    }

    if (pre.dataset['codeHighlighted'] === 'true' && options.force !== true) {
        prepareSvgCodePreview(pre);
        return pre;
    }

    const codeCandidate = resolve('code', pre);
    const code = codeCandidate instanceof HTMLElement ? codeCandidate : pre;
    const content = code.textContent ?? '';
    const languageHint = options.language ?? resolveElementLanguageHint(pre, code);
    disposeLazyCodeSections(pre);
    const highlighted = renderHighlightedCode(content, languageHint, codeRecognitionEnabled, options, pre);
    mergeAttributes(pre, highlighted);
    applyHighlightedPreInPlace(pre, highlighted);
    prepareSvgCodePreview(pre);
    return pre;
};

export { highlight, highlightElement };
