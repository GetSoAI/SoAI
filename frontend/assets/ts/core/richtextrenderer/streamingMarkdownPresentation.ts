/* SoAI - Provisional presentation of incomplete rich text [frontend/assets/ts/core/richtextrenderer/streamingMarkdownPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { collectMarkdownCodeFences, isHorizontalRuleLine, isTableRowStartLine, isTableSeparatorRow, isTaskListDraftLine, matchBlockquoteLine, matchHeadingLine, matchOrderedListLine, matchTaskListLine, matchUnorderedListLine, type MarkdownCodeFence } from '@core/richtextrenderer/richTextBlockSyntax.ts';
import { hasRenderableTableShape } from '@core/richtextrenderer/tableRendering.ts';
import { presentStreamingInlineSource, type StreamingMathHold } from '@core/richtextrenderer/streamingInlinePresentation.ts';
import { collectStreamingLiteralRanges } from '@core/richtextrenderer/streamingLiteralRanges.ts';

type StreamingMarkdownPresentation = { source: string; pendingHeader: string | null };

type StreamingHoldPolicy = boolean | ((headerKey: string) => boolean);

type StreamingMarkdownPresentationOptions = { holdAmbiguousHeader: (headerKey: string) => boolean; onPendingHeader: (headerKey: string | null) => void };

const DISPLAY_MATH_HELD_LINE_LIMIT = 40;

const resolveTableHeaderStage = (lines: readonly string[], headerIndex: number): 'resolved' | 'ambiguous' | 'awaitingBody' => {
    const separator = lines[headerIndex + 1];
    const separatorIsLast = headerIndex + 1 === lines.length - 1;
    if (separator === undefined) return 'ambiguous';
    if (isTableSeparatorRow(separator) && hasRenderableTableShape(lines[headerIndex] ?? '', separator)) {
        const bodyStart = lines[headerIndex + 2]?.trim() ?? '';
        return separatorIsLast || (headerIndex + 2 === lines.length - 1 && (bodyStart === '' || bodyStart === '|')) ? 'awaitingBody' : 'resolved';
    }
    return separatorIsLast && /^[\s|:-]*$/u.test(separator) ? 'ambiguous' : 'resolved';
};

const prepareStreamingText = (source: string, allowHolding: StreamingHoldPolicy): StreamingMarkdownPresentation => {
    const holdHeader = (headerKey: string): boolean => (typeof allowHolding === 'boolean' ? allowHolding : allowHolding(headerKey));
    let pendingHeader: string | null = null;
    const lines = source.split('\n');
    const output: string[] = [];
    const literalRanges = collectStreamingLiteralRanges(source);
    let literalIndex = 0;
    let lineStart = 0;
    let inlineLines: string[] = [];
    let inlinePrefix = '';
    let previousStructured = false;
    const holdMath: StreamingMathHold = ({ offset, content, display }) => {
        if (display && allowHolding !== false && content.split('\n').length <= DISPLAY_MATH_HELD_LINE_LIMIT) return true;
        pendingHeader ??= `math:${output.length}:${offset}`;
        return holdHeader(pendingHeader);
    };
    const flushInline = (provisional = false) => {
        if (inlineLines.length > 0) {
            const content = inlineLines.join('\n');
            const presented = provisional ? presentStreamingInlineSource(content, holdMath) : content;
            if (presented === content) output.push(inlinePrefix + content);
            else if (presented.trim()) output.push(inlinePrefix + presented.trimEnd());
        }
        inlineLines = [];
        inlinePrefix = '';
    };
    let previousIsTable = false;
    for (let index = 0; index < lines.length; index += 1) {
        const line = lines[index] ?? '';
        const lineEnd = lineStart + line.length;
        while ((literalRanges[literalIndex]?.end ?? Infinity) <= lineStart) literalIndex += 1;
        const literal = literalRanges[literalIndex];
        const isFenceLine = literal?.type === 'fence' && literal.start <= lineEnd;
        const insideInlineLiteral = literal?.type === 'inline' && literal.start < lineStart;
        lineStart = lineEnd + 1;
        if (isFenceLine) {
            flushInline();
            output.push(line);
            continue;
        }
        if (insideInlineLiteral) {
            inlineLines.push(line);
            continue;
        }
        if (!isTableRowStartLine(line)) previousIsTable = false;
        else if (isTableSeparatorRow(line)) previousIsTable = true;
        if (isTaskListDraftLine(line)) {
            flushInline();
            output.push(line);
            previousStructured = true;
            continue;
        }
        if (isTableRowStartLine(line) && !isTableSeparatorRow(line)) {
            const headerStage = previousIsTable ? 'resolved' : resolveTableHeaderStage(lines, index);
            if (headerStage === 'ambiguous') pendingHeader ??= `table:${index}`;
            if (headerStage === 'awaitingBody' ? allowHolding !== false : headerStage === 'ambiguous' && holdHeader(`table:${index}`)) {
                flushInline();
                return { source: output.join('\n'), pendingHeader };
            }
        }
        if (isHorizontalRuleLine(line) || line.trim() === '') {
            flushInline(index === lines.length - 1);
            output.push(line);
            previousStructured = false;
            continue;
        }
        const task = matchTaskListLine(line);
        const ordered = matchOrderedListLine(line);
        const unordered = matchUnorderedListLine(line);
        const content = task?.[2] ?? ordered?.[2] ?? unordered?.[1] ?? matchHeadingLine(line)?.[2] ?? matchBlockquoteLine(line)?.[1];
        const structured = content !== undefined || isTableRowStartLine(line);
        if (structured || previousStructured) flushInline();
        if (content !== undefined) inlinePrefix = line.slice(0, line.length - content.length);
        inlineLines.push(content ?? line);
        previousStructured = structured;
    }
    flushInline(true);
    return { source: output.join('\n'), pendingHeader };
};

const resolveOpenFencePresentationEnd = (source: string, fence: MarkdownCodeFence): number => {
    if (fence.bodyStart < source.length || source.endsWith('\n')) return source.length;
    return fence.languageHint.trim() ? source.length - fence.languageHint.length : fence.start;
};

const prepareStreamingMarkdown = (source: string, allowHolding: StreamingHoldPolicy): StreamingMarkdownPresentation => {
    if (!/[`~*$[<\\|\r\n]|(?:^|\s)!$/u.test(source)) return { source, pendingHeader: null };
    const fence = collectMarkdownCodeFences(source).at(-1);
    if (fence === undefined || fence.closed) return prepareStreamingText(source, allowHolding);
    return { source: source.slice(0, resolveOpenFencePresentationEnd(source, fence)), pendingHeader: null };
};

export { prepareStreamingMarkdown };
export type { StreamingMarkdownPresentationOptions };
