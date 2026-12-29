/* SoAI - Canonical inline code and math syntax [frontend/assets/ts/core/richtextrenderer/richTextInlineSyntax.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { processTextLines } from '@core/richtextrenderer/adapters.ts';
import { parseTableRow, resolveRenderableTableEndIndex } from '@core/richtextrenderer/tableRendering.ts';
import type { RichTextTableMode } from '@core/richtextrenderer/types.ts';
import { normalizeListIndentation, collectMarkdownCodeFences } from '@core/richtextrenderer/richTextBlockSyntax.ts';

type InlineCodeRange = { start: number; end: number };
type RichTextMathMatch = { source: string; content: string };

const createInlineCodePattern = (): RegExp => /`([^`]+)`/g;
const createBlockMathPattern = (): RegExp => /\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]/g;
const createInlineMathPattern = (): RegExp => /(?<!\$)\$(?!\$)(?!\s)([^\$\n]+?)(?<!\s)\$(?!\$)(?!\d)|\\\(([\s\S]*?)\\\)/g;

const maskUnclosedMathOpeners = (source: string, opening: string, closing: string): string => {
    const start = source.lastIndexOf(closing) + closing.length;
    const suffixStart = start < closing.length ? 0 : start;
    return source.slice(0, suffixStart) + source.slice(suffixStart).replaceAll(opening, 'x'.repeat(opening.length));
};

const replaceRichTextMath = (source: string, type: 'block' | 'inline', render: (match: RichTextMathMatch) => string): string => {
    const masked = type === 'block' ? maskUnclosedMathOpeners(source, '\\[', '\\]') : maskUnclosedMathOpeners(source, '\\(', '\\)');
    const pattern = type === 'block' ? createBlockMathPattern() : createInlineMathPattern();
    const parts: string[] = [];
    let cursor = 0;
    for (const match of masked.matchAll(pattern)) {
        const end = match.index + match[0].length;
        const raw = source.slice(match.index, end);
        const delimiterLength = match[1] !== undefined ? (type === 'block' ? 2 : 1) : 2;
        parts.push(source.slice(cursor, match.index), render({ source: raw, content: raw.slice(delimiterLength, -delimiterLength) }));
        cursor = end;
    }
    return cursor === 0 ? source : parts.join('') + source.slice(cursor);
};

const collectRichTextCodeRanges = (source: string, context: 'text' | 'inline' = 'text', tableMode: RichTextTableMode = 'strict'): InlineCodeRange[] => {
    const ranges: InlineCodeRange[] = [];
    const collect = (text: string, start: number): void => {
        const mask = (match: RichTextMathMatch): string => 'x'.repeat(match.source.length);
        const withoutBlockMath = context === 'text' ? replaceRichTextMath(text, 'block', mask) : text;
        const withoutMath = context === 'text' ? replaceRichTextMath(withoutBlockMath, 'inline', mask) : text;
        const collectValue = (value: string, resolveOffset: (position: number) => number): void => {
            for (const match of value.matchAll(createInlineCodePattern())) ranges.push({ start: start + resolveOffset(match.index), end: start + resolveOffset(match.index + match[0].length) });
        };
        if (context === 'inline') {
            collectValue(withoutMath, (position) => position);
            return;
        }
        const collectText = (value: string, offset: number): void => {
            if (!value.includes('`')) return;
            const lineMappings: { normalizedStart: number; sourceStart: number }[] = [];
            let normalizedStart = 0;
            let sourceStart = 0;
            const normalizedValue = value
                .split('\n')
                .map((line) => {
                    const normalizedLine = normalizeListIndentation(line);
                    lineMappings.push({ normalizedStart, sourceStart: sourceStart + line.length - normalizedLine.length });
                    normalizedStart += normalizedLine.length + 1;
                    sourceStart += line.length + 1;
                    return normalizedLine;
                })
                .join('\n');
            const resolveSourceOffset = (position: number): number => {
                let lower = 0;
                let upper = lineMappings.length;
                while (lower < upper) {
                    const middle = Math.floor((lower + upper) / 2);
                    if ((lineMappings[middle]?.normalizedStart ?? Infinity) <= position) lower = middle + 1;
                    else upper = middle;
                }
                const mapping = lineMappings[lower - 1];
                if (mapping === undefined) throw new Error('Inline position exceeded its source mapping');
                return mapping.sourceStart + position - mapping.normalizedStart;
            };
            let cursor = 0;
            processTextLines(normalizedValue, new Map(), (inlineSource) => {
                const position = normalizedValue.indexOf(inlineSource, cursor);
                if (position < 0) throw new Error('Inline source exceeded its canonical text region');
                collectValue(inlineSource, (inlineOffset) => offset + resolveSourceOffset(position + inlineOffset));
                cursor = position + inlineSource.length;
                return '';
            });
        };
        const lines = withoutMath.split('\n');
        const offsets: number[] = [];
        let offset = 0;
        for (const line of lines) {
            offsets.push(offset);
            offset += line.length + 1;
        }
        let textStart = 0;
        let lineIndex = 0;
        while (lineIndex < lines.length) {
            const tableEnd = resolveRenderableTableEndIndex(lines, lineIndex, tableMode);
            if (tableEnd === null) {
                lineIndex += 1;
                continue;
            }
            const tableStart = offsets[lineIndex] ?? 0;
            collectText(withoutMath.slice(textStart, tableStart), textStart);
            for (let rowIndex = lineIndex; rowIndex < tableEnd; rowIndex += 1) {
                if (rowIndex === lineIndex + 1) continue;
                const row = lines[rowIndex] ?? '';
                let cellStart = 0;
                for (const cell of parseTableRow(row)) {
                    const position = row.indexOf(cell, cellStart);
                    collectValue(cell, (inlineOffset) => (offsets[rowIndex] ?? 0) + position + inlineOffset);
                    cellStart = position + cell.length;
                }
            }
            lineIndex = tableEnd;
            textStart = offsets[tableEnd] ?? withoutMath.length;
        }
        collectText(withoutMath.slice(textStart), textStart);
    };
    if (context === 'inline') {
        collect(source, 0);
        return ranges;
    }
    let start = 0;
    for (const fence of collectMarkdownCodeFences(source)) {
        collect(source.slice(start, fence.start), start);
        ranges.push({ start: fence.start, end: fence.end });
        start = fence.end;
    }
    collect(source.slice(start), start);
    return ranges;
};

export { createInlineCodePattern, replaceRichTextMath, collectRichTextCodeRanges };
export type { InlineCodeRange };
