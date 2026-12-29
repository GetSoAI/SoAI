/* SoAI - Shared rich text renderer effects [frontend/assets/ts/core/richtextrenderer/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { RICH_TEXT_FOOTNOTE_ACTION } from '@core/richtextrenderer/constants.ts';
import { createInlineCodePattern } from '@core/richtextrenderer/richTextInlineSyntax.ts';
import type { FootnoteDefinition, InlineRenderDependencies } from '@core/richtextrenderer/types.ts';

const PLACEHOLDER_PREFIX = '\uE000SOAI_PH_';
const PLACEHOLDER_SUFFIX = '\uE001';
const PLACEHOLDER_PATTERN = /\uE000SOAI_PH_\d+\uE001/g;

interface PlaceholderState {
    placeholders: Map<string, string>;
    placeholderIndexRef: { value: number };
}

const FOOTNOTE_TOOLTIP_CHARACTER_LIMIT = 1000;

type MarkdownDestinationRenderer = (label: string, destination: string) => string;

export const findMarkdownDestinationEnd = (text: string, destinationStart: number): number => {
    let parenthesisDepth = 1;
    for (let characterIndex = destinationStart; characterIndex < text.length; characterIndex += 1) {
        const character = text[characterIndex];
        if (character === '\\') characterIndex += 1;
        else if (character === '(') parenthesisDepth += 1;
        else if (character === ')') {
            parenthesisDepth -= 1;
            if (parenthesisDepth === 0) return characterIndex;
        }
    }
    return -1;
};

const findMarkdownDestination = (text: string, type: 'image' | 'link', searchStart: number): { start: number; labelStart: number; labelEnd: number } | null => {
    let opening = text.indexOf('[', searchStart);
    while (opening !== -1) {
        const labelEnd = text.indexOf(']', opening + 1);
        if (labelEnd === -1) return null;
        if (text[labelEnd + 1] === '(') {
            while (opening !== -1 && opening < labelEnd) {
                const followsImageMarker = text[opening - 1] === '!';
                if (type === 'image' ? followsImageMarker : !followsImageMarker && opening + 1 < labelEnd) return { start: type === 'image' ? opening - 1 : opening, labelStart: opening + 1, labelEnd };
                opening = text.indexOf('[', opening + 1);
            }
        }
        opening = text.indexOf('[', labelEnd + 1);
    }
    return null;
};

const replaceClosedSyntax = (text: string, closing: string, pattern: RegExp, render: (match: string, content: string) => string): string => {
    const closedEnd = text.lastIndexOf(closing) + closing.length;
    return closedEnd < closing.length ? text : text.slice(0, closedEnd).replace(pattern, render) + text.slice(closedEnd);
};

const replaceMarkdownDestinations = (text: string, type: 'image' | 'link', render: MarkdownDestinationRenderer): string => {
    let output = '';
    let sourceOffset = 0;
    let match = findMarkdownDestination(text, type, 0);
    while (match) {
        const label = text.slice(match.labelStart, match.labelEnd);
        const destinationStart = match.labelEnd + 2;
        const destinationEnd = findMarkdownDestinationEnd(text, destinationStart);
        if (destinationEnd === -1) break;
        output += text.slice(sourceOffset, match.start);
        output += render(label, text.slice(destinationStart, destinationEnd));
        sourceOffset = destinationEnd + 1;
        match = findMarkdownDestination(text, type, sourceOffset);
    }
    return sourceOffset === 0 ? text : output + text.slice(sourceOffset);
};

export const restorePlaceholders = (text: string, placeholders: Map<string, string>): string => {
    if (placeholders.size === 0) {
        return text;
    }
    let result = text;
    const maxPasses = placeholders.size + 1;
    for (let pass = 0; pass < maxPasses; pass++) {
        const resolved = result.replace(PLACEHOLDER_PATTERN, (match) => placeholders.get(match) ?? '');
        if (resolved === result) {
            break;
        }
        result = resolved;
    }
    return result;
};

export const createPlaceholder = (html: string, placeholders: Map<string, string>, placeholderIndexRef: { value: number }): string => {
    const key = `${PLACEHOLDER_PREFIX}${placeholderIndexRef.value}${PLACEHOLDER_SUFFIX}`;
    placeholders.set(key, html);
    placeholderIndexRef.value += 1;
    return key;
};

export const createPlaceholderState = (): PlaceholderState => ({
    placeholders: new Map(),
    placeholderIndexRef: { value: 0 }
});

const renderVisibleUrlLink = (writtenUrl: string, sanitizedUrl: string, dependencies: InlineRenderDependencies): string => {
    const escapedUrl = dependencies.escapeHtml(sanitizedUrl);
    const label = sanitizedUrl === `${writtenUrl}/` ? dependencies.escapeHtml(writtenUrl) : escapedUrl;
    return `<a dir="auto" href="${escapedUrl}" class="external-link-confirmation" data-href="${escapedUrl}">${label}</a>`;
};

const replaceAngleBracketAutolinks = (text: string, createPlaceholderFunctionValue: (html: string) => string, dependencies: InlineRenderDependencies): string =>
    replaceClosedSyntax(text, '>', /<(https?:\/\/[^>]+)>/gi, (_match, url: string) => {
        const sanitizedUrl = dependencies.sanitizeUrl(url);
        if (!sanitizedUrl) {
            return `<${url}>`;
        }
        return createPlaceholderFunctionValue(renderVisibleUrlLink(url, sanitizedUrl, dependencies));
    });

const trimBareUrlTrailingPunctuation = (candidateUrl: string): string => {
    let openingParenthesisCount = 0;
    let closingParenthesisCount = 0;
    for (const character of candidateUrl) {
        if (character === '(') openingParenthesisCount += 1;
        if (character === ')') closingParenthesisCount += 1;
    }
    let urlEnd = candidateUrl.length;
    while (urlEnd > 0) {
        const trailingCharacter = candidateUrl.charAt(urlEnd - 1);
        if ('.,;:!?]}'.includes(trailingCharacter)) {
            urlEnd -= 1;
            continue;
        }
        if (trailingCharacter === ')' && closingParenthesisCount > openingParenthesisCount) {
            closingParenthesisCount -= 1;
            urlEnd -= 1;
            continue;
        }
        break;
    }
    return candidateUrl.slice(0, urlEnd);
};

const replaceBareUrls = (text: string, createPlaceholderFunctionValue: (html: string) => string, dependencies: InlineRenderDependencies): string =>
    text.replace(/(?<!["'])(https?:\/\/[^\s<>\[\]"']+)/g, (_match, candidateUrl: string) => {
        const url = trimBareUrlTrailingPunctuation(candidateUrl);
        const trailingText = candidateUrl.slice(url.length);
        const sanitizedUrl = dependencies.sanitizeUrl(url);
        if (!sanitizedUrl) {
            return candidateUrl;
        }
        return `${createPlaceholderFunctionValue(renderVisibleUrlLink(url, sanitizedUrl, dependencies))}${trailingText}`;
    });

const replaceMarkdownLinks = (text: string, createPlaceholderFunctionValue: (html: string) => string, dependencies: InlineRenderDependencies): string =>
    replaceMarkdownDestinations(text, 'link', (linkText, url) => {
        const sanitizedUrl = dependencies.sanitizeUrl(url);
        if (!sanitizedUrl) {
            return `[${linkText}](${url})`;
        }
        const escapedText = dependencies.escapeHtml(linkText);
        const escapedUrl = dependencies.escapeHtml(sanitizedUrl);
        const isExternalHttpUrl = /^https?:\/\//i.test(sanitizedUrl);
        if (isExternalHttpUrl) {
            return createPlaceholderFunctionValue(`<a dir="auto" href="${escapedUrl}" class="external-link-confirmation" data-href="${escapedUrl}">${escapedText}</a>`);
        }
        return createPlaceholderFunctionValue(`<a dir="auto" href="${escapedUrl}">${escapedText}</a>`);
    });

export const renderInlineFormatting = (value: string, createPlaceholderFunctionValue: (html: string) => string, dependencies: InlineRenderDependencies): string => {
    let text = value;

    text = replaceMarkdownLinks(text, createPlaceholderFunctionValue, dependencies);

    text = replaceAngleBracketAutolinks(text, createPlaceholderFunctionValue, dependencies);
    text = replaceBareUrls(text, createPlaceholderFunctionValue, dependencies);

    return text;
};

export const renderInlineText = (value: string, footnotes: Map<string, FootnoteDefinition> = new Map(), dependencies: InlineRenderDependencies, placeholderState?: PlaceholderState): string => {
    const state = placeholderState ?? createPlaceholderState();
    const createPlaceholderFunctionValue = (html: string): string => createPlaceholder(html, state.placeholders, state.placeholderIndexRef);

    let text = value;

    text = text.replace(createInlineCodePattern(), (_match, code: string) => {
        return createPlaceholderFunctionValue(`<code>${dependencies.escapeHtml(code)}</code>`);
    });

    text = replaceMarkdownDestinations(text, 'image', (altText, imageUrl) => {
        const sanitizedUrl = dependencies.sanitizeImage(imageUrl);
        if (!sanitizedUrl) {
            return '';
        }
        const escapedAlt = dependencies.escapeHtml(altText);
        const escapedUrl = dependencies.escapeHtml(sanitizedUrl);
        return createPlaceholderFunctionValue(`<img src="${escapedUrl}" alt="${escapedAlt}" class="markdown-image" loading="lazy">`);
    });

    text = replaceClosedSyntax(text, ']', /\[\^([^\]]+)\]/g, (_match, footnoteId: string) => {
        const escapedId = dependencies.escapeHtml(footnoteId);
        const footnoteContent = footnotes.get(footnoteId)?.content ?? '';
        const tooltipContent = footnoteContent.length > FOOTNOTE_TOOLTIP_CHARACTER_LIMIT ? `${footnoteContent.slice(0, FOOTNOTE_TOOLTIP_CHARACTER_LIMIT)}…` : footnoteContent;
        const tooltipAttr = tooltipContent ? ` data-tooltip="${dependencies.escapeHtml(tooltipContent).replace(/\n/g, '&#10;')}"` : '';
        return createPlaceholderFunctionValue(`<sup class="footnote-ref"><a data-action="${RICH_TEXT_FOOTNOTE_ACTION}" data-footnote-reference="${escapedId}" id="fnref-${escapedId}" href="#fn-${escapedId}"${tooltipAttr}>[${escapedId}]</a></sup>`);
    });

    text = replaceMarkdownLinks(text, createPlaceholderFunctionValue, dependencies);

    text = text.replace(/<br\s*\/?>/gi, () => createPlaceholderFunctionValue('<br>'));
    text = replaceAngleBracketAutolinks(text, createPlaceholderFunctionValue, dependencies);

    const renderEmphasis = (tag: 'strong' | 'em', content: string): string => {
        const rendered = renderInlineFormatting(content, createPlaceholderFunctionValue, dependencies);
        return createPlaceholderFunctionValue(`<${tag} dir="auto">${dependencies.escapeHtml(rendered)}</${tag}>`);
    };
    const renderItalics = (source: string): string => source.replace(/(?<!\*)\*([^*\s][^*\n]*)\*(?!\*(?!\*)|\*{3})/g, (_match, content: string) => renderEmphasis('em', content));
    text = renderItalics(text);
    text = text.replace(/\*\*([^*]+)\*\*/g, (_match, content: string) => renderEmphasis('strong', content));
    text = renderItalics(text);

    text = text.replace(/~~([^~]+)~~/g, (_match, content: string) => {
        return createPlaceholderFunctionValue(`<del dir="auto">${dependencies.escapeHtml(content)}</del>`);
    });

    text = replaceBareUrls(text, createPlaceholderFunctionValue, dependencies);

    return restorePlaceholders(dependencies.escapeHtml(text), state.placeholders).replace(/\n/g, '<br>');
};

export type { PlaceholderState };
