/* SoAI - Chat feature render markdown [frontend/assets/ts/features/chat/message/messageview/renderMarkdown.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveRichTextBlockDirection } from '@core/richtextrenderer/blockDirection.ts';
import { collectRichTextCodeRanges, type InlineCodeRange } from '@core/richtextrenderer/richTextInlineSyntax.ts';
import { collectMarkdownCodeFences, matchBlockquoteLine, matchOrderedListLine, matchUnorderedListLine } from '@core/richtextrenderer/richTextBlockSyntax.ts';
import { extractFootnoteDefinitions } from '@core/richtextrenderer/mappers.ts';
import type { FootnoteDefinition, RenderOptions } from '@core/richtextrenderer/types.ts';
import { i18n } from '@core/i18n/index.ts';
import type { RichTextTableMode } from '@core/richtextrenderer/service.ts';
import { resolveRenderableTableEndIndex } from '@core/richtextrenderer/tableRendering.ts';
import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { resolveInlineMediaCardIdentityKey, resolveInlineMediaTokenIdentity } from '@features/chat/message/enhancers/inlineMultimediaCardDataset.ts';
import { renderInlineMediaPendingCardHtml } from '@features/chat/message/enhancers/inlineMultimediaPendingCard.ts';
import { PREVIEW_REFERENCE_PATTERN, PREVIEW_REFERENCE_START, normalizeIndentedPreviewReferenceTokenLines, parsePreviewReferenceTokenMatch, parseTrailingPreviewReferenceDraft, type PreviewReferenceToken } from '@features/chat/message/enhancers/inlineMultimediaPreviewContract.ts';
import { resolveInlineMultimediaReferenceTitle } from '@features/chat/message/enhancers/inlineMultimediaReferenceTitle.ts';
import { resolveInlineMultimediaPreviewTokenRoute } from '@features/chat/message/enhancers/inlineMultimediaPreviewTokenResolution.ts';
import type { ChatMessageRenderHost } from '@features/chat/message/messageview/types.ts';

const wrapIconHtml = (iconHtml: string): string => {
    const trimmed = iconHtml.trim();
    if (!trimmed) {
        return '';
    }
    return `<span class="ui-icon" aria-hidden="true">${trimmed}</span>`;
};

const renderMessageCodeBlock = (host: ChatMessageRenderHost, descriptor: { html: string; value: string }): string => {
    const copyLabel = host.escapeAttribute(i18n.t('chat.message.actions.copyCode'));
    const copyIcon = wrapIconHtml(host.getIconHtml('copy', { size: 14, strokeWidth: 1.5 }));
    const encoded = host.escapeAttribute(encodeURIComponent(descriptor.value));
    const button = `<button type="button" class="code-copy-btn ui-icon-button ui-icon-button-small ui-variant-neutral" data-action="chat:copy-code-block" aria-label="${copyLabel}" data-tooltip="${copyLabel}" data-code="${encoded}">${copyIcon}</button>`;
    return `<div class="message-code-block">${descriptor.html}${button}</div>`;
};

const PREVIEW_TOKEN_PLACEHOLDER_PREFIX = '\uE002SOAI_PREVIEW_';
const PREVIEW_BODY_PLACEHOLDER_PREFIX = '\uE002SOAI_PREVIEW_BODY_';
const PREVIEW_TOKEN_PLACEHOLDER_SUFFIX = '\uE003';

const restorePreviewPlaceholders = (html: string, htmlByPlaceholder: ReadonlyMap<string, string>): string => {
    let restoredHtml = html;
    for (const [placeholder, replacementHtml] of htmlByPlaceholder.entries()) {
        restoredHtml = restoredHtml.split(placeholder).join(replacementHtml);
    }
    return restoredHtml;
};

const restoreBodyPreviewPlaceholders = (host: ChatMessageRenderHost, html: string, references: ReadonlyMap<string, { html: string; raw: string }>): string => {
    if (references.size === 0) return html;
    let inLink = false;
    return html
        .split(/(<(?:[^<>"']|"[^"]*"|'[^']*')*>)/u)
        .map((part, index) => {
            const isTag = index % 2 === 1;
            if (isTag && /^<a[\s>]/iu.test(part)) inLink = true;
            if (isTag && /^<\/a>/iu.test(part)) inLink = false;
            return part.replace(/\uE002SOAI_PREVIEW_BODY_\d+\uE003/gu, (placeholder) => {
                const reference = references.get(placeholder);
                if (reference === undefined) return placeholder;
                if (isTag) return host.escapeAttribute(reference.raw);
                return inLink ? host.escapeHtml(reference.raw) : reference.html;
            });
        })
        .join('');
};

const protectInlinePreviewTokens = (host: ChatMessageRenderHost, content: string): { protectedContent: string; restore: (html: string) => string } => {
    if (!content.includes(PREVIEW_REFERENCE_START)) return { protectedContent: content, restore: (html) => html };
    PREVIEW_REFERENCE_PATTERN.lastIndex = 0;
    const fences = collectMarkdownCodeFences(content);
    const htmlByPlaceholder = new Map<string, string>();
    const parts: string[] = [];
    let cursor = 0;
    let fenceIndex = 0;
    const protect = (start: number, raw: string): void => {
        while ((fences[fenceIndex]?.end ?? Infinity) <= start) fenceIndex += 1;
        if ((fences[fenceIndex]?.start ?? Infinity) <= start) return;
        const placeholder = `${PREVIEW_TOKEN_PLACEHOLDER_PREFIX}${String(htmlByPlaceholder.size)}${PREVIEW_TOKEN_PLACEHOLDER_SUFFIX}`;
        htmlByPlaceholder.set(placeholder, host.escapeHtml(raw));
        parts.push(content.slice(cursor, start), placeholder);
        cursor = start + raw.length;
    };
    for (const match of content.matchAll(PREVIEW_REFERENCE_PATTERN)) protect(match.index, match[0]);
    const draft = parseTrailingPreviewReferenceDraft(content);
    if (draft !== null) protect(content.length - draft.raw.length, draft.raw);
    parts.push(content.slice(cursor));
    return { protectedContent: parts.join(''), restore: (html) => restorePreviewPlaceholders(html, htmlByPlaceholder) };
};

const renderPlainTextContent = (host: ChatMessageRenderHost, content: string): string => {
    const escape = (text: string): string => host.escapeHtml(text).replace(/\n/g, '<br>');
    const parts: string[] = [];
    let cursor = 0;
    for (const fence of collectMarkdownCodeFences(content)) {
        parts.push(escape(content.slice(cursor, fence.start)), `<span data-inline-media-literal>${escape(content.slice(fence.start, fence.end))}</span>`);
        cursor = fence.end;
    }
    parts.push(escape(content.slice(cursor)));
    const html = parts.join('');
    return `<p dir="${resolveRichTextBlockDirection(html)}">${html}</p>`;
};

type MarkdownRenderOptions = { tableMode?: RichTextTableMode; sortableTables?: boolean; footnotes?: ReadonlyMap<string, FootnoteDefinition>; omitFootnotes?: boolean; allowPreviewCards?: boolean };

const renderMarkdownTextChunk = (host: ChatMessageRenderHost, content: string, options: MarkdownRenderOptions): string => {
    if (!content) {
        return '';
    }
    if (!host.isRichTextEnabled()) {
        return renderPlainTextContent(host, content);
    }
    const protectedTokens = protectInlinePreviewTokens(host, content);
    const tableModeOptions = options.tableMode === undefined ? {} : { tableMode: options.tableMode };
    const tableSortOptions = options.sortableTables === true ? { tableSortAction: CHAT_ACTIONS.SORT_MARKDOWN_TABLE } : {};
    const renderOptions: Omit<RenderOptions, 'wrapCodeBlock'> = { ...tableModeOptions, ...tableSortOptions };
    if (options.footnotes !== undefined) renderOptions.footnotes = options.footnotes;
    if (options.omitFootnotes !== undefined) renderOptions.omitFootnotes = options.omitFootnotes;
    return protectedTokens.restore(host.renderRichText(protectedTokens.protectedContent, (descriptor) => renderMessageCodeBlock(host, descriptor), renderOptions));
};

const renderPendingPreviewCard = (host: ChatMessageRenderHost, routedToken: PreviewReferenceToken): string => {
    return renderInlineMediaPendingCardHtml(host, {
        type: routedToken.type,
        target: routedToken.target,
        label: routedToken.label,
        raw: routedToken.raw
    });
};

const renderInlinePreviewReference = (host: ChatMessageRenderHost, routedToken: PreviewReferenceToken): string => {
    const title = resolveInlineMultimediaReferenceTitle(routedToken) ?? routedToken.target;
    return `<span class="chat-inline-media-reference" dir="auto" data-tooltip="${host.escapeAttribute(routedToken.target)}">${host.escapeHtml(title)}</span>`;
};

const visitPreviewReferenceSegments = (line: string, codeRanges: readonly InlineCodeRange[], lineStart: number, visitor: { text: (value: string) => void; reference: (rawToken: string, token: PreviewReferenceToken | null) => void }): void => {
    let codeIndex = 0;
    let codeEnd = codeRanges.length;
    while (codeIndex < codeEnd) {
        const middleIndex = Math.floor((codeIndex + codeEnd) / 2);
        if ((codeRanges[middleIndex]?.end ?? Infinity) <= lineStart) codeIndex = middleIndex + 1;
        else codeEnd = middleIndex;
    }
    PREVIEW_REFERENCE_PATTERN.lastIndex = 0;
    let lastIndex = 0;
    for (const rawMatch of line.matchAll(PREVIEW_REFERENCE_PATTERN)) {
        const matchIndex = rawMatch.index;
        const rawToken = String(rawMatch[0] ?? '');
        if (matchIndex === undefined || !rawToken) {
            continue;
        }
        visitor.text(line.slice(lastIndex, matchIndex));
        while ((codeRanges[codeIndex]?.end ?? Infinity) <= lineStart + matchIndex) codeIndex += 1;
        const code = codeRanges[codeIndex];
        if (code !== undefined && code.start <= lineStart + matchIndex && code.end > lineStart + matchIndex) visitor.text(rawToken);
        else visitor.reference(rawToken, parsePreviewReferenceTokenMatch(rawMatch));
        lastIndex = matchIndex + rawToken.length;
    }
    visitor.text(line.slice(lastIndex));
};

const renderMarkdownContentWithPreviewCards = (host: ChatMessageRenderHost, content: string, options: MarkdownRenderOptions): string => {
    const footnoteResult = host.isRichTextEnabled() ? extractFootnoteDefinitions(content) : null;
    const footnoteCards: string[] = [];
    for (const definition of footnoteResult?.footnotes.values() ?? []) {
        let content = '';
        visitPreviewReferenceSegments(definition.content, collectRichTextCodeRanges(definition.content, 'inline'), 0, {
            text: (value) => {
                content += value;
            },
            reference: (rawToken, token) => {
                if (token === null) {
                    content += rawToken;
                    return;
                }
                const routedToken = resolveInlineMultimediaPreviewTokenRoute(token);
                content += resolveInlineMultimediaReferenceTitle(routedToken) ?? routedToken.target;
                footnoteCards.push(renderPendingPreviewCard(host, routedToken));
            }
        });
        definition.content = content;
    }
    const chunkOptions = footnoteResult === null ? options : { ...options, footnotes: footnoteResult.footnotes, omitFootnotes: true };
    const parts: string[] = [];
    const bodyHtmlByPlaceholder = new Map<string, { html: string; raw: string }>();
    const tableCardTokensByIdentity = new Map<string, PreviewReferenceToken>();
    const tableMode = options.tableMode ?? 'strict';
    let pendingText = '';
    let tableEndIndex: number | null = null;
    const bodySource = footnoteResult?.processedText ?? content;
    const codeSource = bodySource.replace(PREVIEW_REFERENCE_PATTERN, (token: string) => 'x'.repeat(token.length));
    const richTextEnabled = host.isRichTextEnabled();
    const codeRanges = richTextEnabled ? collectRichTextCodeRanges(codeSource, 'text', tableMode) : collectMarkdownCodeFences(codeSource);
    const lines = bodySource.split('\n');
    let sourceOffset = 0;
    const tableDetectionLines = lines.map((line) => (line.includes(PREVIEW_REFERENCE_START) ? line.replace(PREVIEW_REFERENCE_PATTERN, PREVIEW_BODY_PLACEHOLDER_PREFIX) : line));
    const appendPendingText = (value: string): void => {
        pendingText += value;
    };
    const flushPendingText = (): void => {
        if (!pendingText.trim()) {
            pendingText = '';
            return;
        }
        parts.push(restoreBodyPreviewPlaceholders(host, renderMarkdownTextChunk(host, pendingText, chunkOptions), bodyHtmlByPlaceholder));
        pendingText = '';
        bodyHtmlByPlaceholder.clear();
    };
    const closeTable = (): void => {
        tableEndIndex = null;
        if (tableCardTokensByIdentity.size <= 0) {
            return;
        }
        flushPendingText();
        for (const routedToken of tableCardTokensByIdentity.values()) {
            parts.push(renderPendingPreviewCard(host, routedToken));
        }
        tableCardTokensByIdentity.clear();
    };
    const appendPlaceholder = (raw: string, html: string): void => {
        const placeholder = `${PREVIEW_BODY_PLACEHOLDER_PREFIX}${String(bodyHtmlByPlaceholder.size)}${PREVIEW_TOKEN_PLACEHOLDER_SUFFIX}`;
        pendingText += placeholder;
        bodyHtmlByPlaceholder.set(placeholder, { html, raw });
    };
    const appendTableReference = (rawToken: string, token: PreviewReferenceToken | null): void => {
        if (token === null) {
            appendPlaceholder(rawToken, host.escapeHtml(rawToken));
            return;
        }
        const routedToken = resolveInlineMultimediaPreviewTokenRoute(token);
        appendPlaceholder(rawToken, renderInlinePreviewReference(host, routedToken));
        const identityKey = resolveInlineMediaCardIdentityKey(resolveInlineMediaTokenIdentity(routedToken)) ?? routedToken.raw;
        if (!tableCardTokensByIdentity.has(identityKey)) {
            tableCardTokensByIdentity.set(identityKey, routedToken);
        }
    };
    const appendPreviewCard = (rawToken: string, token: PreviewReferenceToken | null): void => {
        if (token === null) {
            pendingText += rawToken;
            return;
        }
        flushPendingText();
        parts.push(renderPendingPreviewCard(host, resolveInlineMultimediaPreviewTokenRoute(token)));
    };
    const appendContainedPreview = (rawToken: string, token: PreviewReferenceToken | null): void => {
        if (token === null) pendingText += rawToken;
        else appendPlaceholder(rawToken, renderPendingPreviewCard(host, resolveInlineMultimediaPreviewTokenRoute(token)));
    };
    for (let lineIndex = 0; lineIndex < lines.length; lineIndex += 1) {
        const line = lines[lineIndex] ?? '';
        const newline = lineIndex < lines.length - 1 ? '\n' : '';
        const lineStart = sourceOffset;
        sourceOffset += line.length + newline.length;
        if (tableEndIndex !== null && lineIndex >= tableEndIndex) {
            closeTable();
        }
        if (tableEndIndex === null) {
            tableEndIndex = resolveRenderableTableEndIndex(tableDetectionLines, lineIndex, tableMode);
        }
        if (!line.includes(PREVIEW_REFERENCE_START)) {
            pendingText += `${line}${newline}`;
            continue;
        }
        const inMarkdownContainer = richTextEnabled && (matchOrderedListLine(line) || matchUnorderedListLine(line) || matchBlockquoteLine(line));
        const appendReference = tableEndIndex !== null ? appendTableReference : inMarkdownContainer ? appendContainedPreview : appendPreviewCard;
        visitPreviewReferenceSegments(line, codeRanges, lineStart, { text: appendPendingText, reference: appendReference });
        pendingText += newline;
    }
    closeTable();
    flushPendingText();
    parts.push(...footnoteCards);
    if (footnoteResult !== null && footnoteResult.footnotes.size > 0) parts.push(host.renderRichText('', (descriptor) => renderMessageCodeBlock(host, descriptor), { footnotes: footnoteResult.footnotes }));
    return parts.join('');
};

const renderMarkdownContent = (host: ChatMessageRenderHost, content: string, options: MarkdownRenderOptions = {}): string => {
    const normalizedContent = normalizeIndentedPreviewReferenceTokenLines(content);
    if (options.allowPreviewCards !== false && host.isInlineMultimediaPreviewsEnabled() && normalizedContent.includes(PREVIEW_REFERENCE_START)) {
        return renderMarkdownContentWithPreviewCards(host, normalizedContent, options);
    }
    return renderMarkdownTextChunk(host, normalizedContent, options);
};

export { renderMarkdownContent, renderMessageCodeBlock };
