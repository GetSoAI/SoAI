/* SoAI - DOM-free syntax highlighting to HTML strings [frontend/assets/ts/core/syntaxhighlighter/highlightToHtml.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { escapeHtml } from '@core/security/textSanitizer.ts';
import { prepareCodeBlock } from '@core/syntaxhighlighter/service.ts';
import { collectTokens, collectUnfinishedTokens, shouldDeferCodeTokens, visitTokenSegments } from '@core/syntaxhighlighter/tokenization.ts';
import type { HighlightOptions, Token } from '@core/syntaxhighlighter/types.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';

const renderTokenizedHtml = (content: string, tokens: Token[]): string => {
    if (tokens.length === 0) {
        return escapeHtml(content);
    }
    const parts: string[] = [];
    visitTokenSegments(content, tokens, (segment, className) => {
        const escaped = escapeHtml(segment);
        parts.push(className === null ? escaped : `<span class="${className}">${escaped}</span>`);
    });
    return parts.join('');
};

const highlightToHtml = (content: JsonValue | null | undefined, language: JsonValue | null | undefined, codeRecognitionEnabled: boolean, options: HighlightOptions = {}): string => {
    const { text, defId, grammar, svgPreview, htmlPreview, languageLabel, isPlainText } = prepareCodeBlock(content, language, codeRecognitionEnabled, options.htmlPreview === true);
    const variant = isPlainText ? 'text' : 'code';

    const classNames: string[] = ['code-block'];
    if (isPlainText) {
        classNames.push('code-block-plain');
    }
    if (options?.className) {
        classNames.push(options.className);
    }
    if (options?.wrap === true) {
        classNames.push('code-block-wrap');
    }

    const codeClassName = `code language-${defId}`;
    const tokenize = grammar && grammar.length > 0 && defId !== 'plaintext';
    const deferred = tokenize && shouldDeferCodeTokens(text);
    const codeHtml = !tokenize || deferred ? escapeHtml(text) : renderTokenizedHtml(text, options.unfinished === true ? collectUnfinishedTokens(text, grammar) : collectTokens(text, grammar));
    const emptyPlaceholder = options.unfinished === true ? '' : escapeHtml(i18n.t('common.placeholders.emptyCodeBlock'));

    return `<pre class="${classNames.join(' ')}" ${svgPreview ? 'data-svg-code="true" ' : htmlPreview ? 'data-html-code="true" ' : ''}${deferred ? '' : 'data-code-highlighted="true" '}data-language="${escapeHtml(defId)}" data-language-label="${escapeHtml(languageLabel)}" data-variant="${escapeHtml(variant)}"><code class="${escapeHtml(codeClassName)}" data-language="${escapeHtml(defId)}" data-empty-placeholder="${emptyPlaceholder}">${codeHtml}</code></pre>`;
};

export { highlightToHtml };
