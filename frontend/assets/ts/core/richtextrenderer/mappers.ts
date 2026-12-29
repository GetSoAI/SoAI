/* SoAI - Shared rich text renderer mappers [frontend/assets/ts/core/richtextrenderer/mappers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveRichTextBlockDirection } from '@core/richtextrenderer/blockDirection.ts';
import { RICH_TEXT_FOOTNOTE_ACTION } from '@core/richtextrenderer/constants.ts';
import type { FootnoteDefinition, FootnoteProcessResult, RenderBlock } from '@core/richtextrenderer/types.ts';
import { collectStreamingLiteralRanges } from '@core/richtextrenderer/streamingLiteralRanges.ts';
import { collectMarkdownCodeFences } from '@core/richtextrenderer/richTextBlockSyntax.ts';

export const normalizeMultilineInput = (content: string): string => {
    return String(content ?? '').replace(/\r\n?/g, '\n');
};

export const buildRenderBlocks = (content: string, normalizeLanguageHintWithAlias: (rawLanguageHint: string | undefined | null) => string | null): RenderBlock[] => {
    const blocks: RenderBlock[] = [];
    let lastIndex = 0;
    for (const fence of collectMarkdownCodeFences(content)) {
        if (fence.start > lastIndex) blocks.push({ type: 'text', value: content.slice(lastIndex, fence.start) });
        const language = normalizeLanguageHintWithAlias(fence.languageHint);
        blocks.push({ type: 'code', value: content.slice(fence.bodyStart, fence.bodyEnd), closed: fence.closed, language: !fence.closed && language?.startsWith('mermaid') ? null : language });
        lastIndex = fence.end;
    }
    if (lastIndex < content.length) {
        blocks.push({ type: 'text', value: content.slice(lastIndex) });
    }
    if (blocks.length === 0) {
        blocks.push({ type: 'text', value: content });
    }
    return blocks;
};

export const extractFootnoteDefinitions = (text: string): FootnoteProcessResult => {
    const footnotes = new Map<string, FootnoteDefinition>();
    const definitionPattern = /^\[\^([^\]\n]+)\]:[\t ]*([^\n]*)(?:\n(?: {4}|\t)(?![\t ]*(?:`{3,}|~{3,}))[^\n]+)*/gm;
    const literals = collectStreamingLiteralRanges(text, 'finalized');
    let literalIndex = 0;
    const processedText = text.replace(definitionPattern, (fullMatch: string, id: string, content: string, offset: number) => {
        while ((literals[literalIndex]?.end ?? Infinity) <= offset) literalIndex += 1;
        const literal = literals[literalIndex];
        if (literal !== undefined && literal.start < offset && literal.end > offset) return fullMatch;
        const continuation = fullMatch
            .split('\n')
            .slice(1)
            .map((line) => line.replace(/^(?: {4}|\t)/, ''));
        const body = [content.trim(), ...continuation].filter((line) => line.trim()).join('\n');
        if (!body) return fullMatch;
        footnotes.set(id, { id, content: body });
        return '';
    });
    return { processedText, footnotes };
};

export const buildFootnotesSection = (footnotes: Map<string, FootnoteDefinition>, renderInlineText: (value: string, footnotesMap: Map<string, FootnoteDefinition>) => string, escapeHtml: (value: string) => string, translateBackRef: () => string): string => {
    if (footnotes.size === 0) {
        return '';
    }
    const usedFootnotes = Array.from(footnotes.values());
    if (usedFootnotes.length === 0) {
        return '';
    }
    let footnoteItems = '';
    for (const footnote of usedFootnotes) {
        const escapedId = escapeHtml(footnote.id);
        const renderedContent = renderInlineText(footnote.content, footnotes);
        const backReferenceLabel = escapeHtml(translateBackRef());
        footnoteItems += `<li dir="auto" id="fn-${escapedId}" data-footnote-definition="${escapedId}" class="footnote-item"><span class="footnote-content">${renderedContent}</span><a data-action="${RICH_TEXT_FOOTNOTE_ACTION}" data-footnote-backref="${escapedId}" href="#fnref-${escapedId}" class="footnote-backref" aria-label="${backReferenceLabel}">↩</a></li>`;
    }
    return `<section class="footnotes-section"><hr class="footnotes-separator"><ol dir="${resolveRichTextBlockDirection(footnoteItems)}" class="footnotes-list">${footnoteItems}</ol></section>`;
};
