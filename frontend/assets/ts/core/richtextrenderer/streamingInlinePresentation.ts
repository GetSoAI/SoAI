/* SoAI - Provisional presentation of incomplete inline rich text [frontend/assets/ts/core/richtextrenderer/streamingInlinePresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { findMarkdownDestinationEnd } from '@core/richtextrenderer/effects.ts';

type StreamingMathHold = (inputs: { offset: number; content: string; display: boolean }) => boolean;
type OpenedDelimiter = { delimiter: string; end: number };
type SyntaxSpan = { complete: true; end: number } | { complete: false; hold: boolean };

const MATH_CLOSINGS: ReadonlyMap<string, string> = new Map([
    ['$$', '$$'],
    ['$', '$'],
    ['\\(', '\\)'],
    ['\\[', '\\]']
]);
const PROSE_PATTERN = /(?:^|\s)[a-z]{2,}\s+(?:[a-z]+\s+)?[a-z]{2,}[\s,.;:!?]/iu;
const NON_MATH_DOLLAR_PATTERN = /^\s|\n|\*\*|^\d[\d.,]*\s+[a-z]{2,}/iu;
const ANGLE_SYNTAX_OPENERS = ['<br', '<http://', '<https://'];
const CALLOUT_PATTERN = /^\[![a-z]/iu;
const LIST_MARKER_PATTERN = /^(\s*[-+*]\s+)/u;

const readsAsProse = (mathSource: string): boolean => PROSE_PATTERN.test(mathSource.replace(/\\[a-z]+\{[^}]*(?:\}|$)/giu, ''));

const isPartialAngleSyntax = (source: string): boolean => {
    if (/[>\n]/u.test(source)) return false;
    const candidate = source.toLowerCase();
    return ANGLE_SYNTAX_OPENERS.some((opener) => opener.startsWith(candidate)) || /^<(?:br\s*\/?|https?:\/\/\S*)$/u.test(candidate);
};

const resolveImageSpan = (source: string, offset: number): SyntaxSpan => {
    const continuesOnLine = !source.includes('\n', offset);
    const labelEnd = source.indexOf(']', offset + 2);
    if (labelEnd < 0 || labelEnd === source.length - 1) return { complete: false, hold: continuesOnLine };
    if (source.charAt(labelEnd + 1) !== '(') return { complete: false, hold: false };
    const destinationEnd = findMarkdownDestinationEnd(source, labelEnd + 2);
    return destinationEnd < 0 ? { complete: false, hold: continuesOnLine } : { complete: true, end: destinationEnd + 1 };
};

const resolveReferenceSpan = (source: string, offset: number): SyntaxSpan => {
    const closing = source.startsWith('[[', offset) ? ']]' : ']';
    const end = source.indexOf(closing, offset + 2);
    if (end >= 0) return { complete: true, end: end + closing.length };
    return { complete: false, hold: closing === ']' && !/\s/u.test(source.slice(offset)) };
};

const resolveMathDelimiter = (source: string, offset: number): string | null => {
    const pair = source.slice(offset, offset + 2);
    if (MATH_CLOSINGS.has(pair)) return pair;
    return source.charAt(offset) === '$' ? '$' : null;
};

const resolveTrailingRunStart = (source: string): number => {
    const marker = source.at(-1) ?? '';
    if (!/[*~`]/u.test(marker)) return source.length;
    let start = source.length;
    while (source.charAt(start - 1) === marker) start -= 1;
    return start;
};

const presentStreamingInlineSource = (initialSource: string, holdMath: StreamingMathHold): string => {
    let source = initialSource;
    const opened: OpenedDelimiter[] = [];
    let rendered = '';
    let offset = 0;
    let nextLabelEnd = source.indexOf(']');
    let taskMarkerEnd = LIST_MARKER_PATTERN.exec(source)?.[0].length ?? -1;
    let trailingRunStart = resolveTrailingRunStart(source);
    const renderThrough = (end: number): void => {
        rendered += source.slice(offset, end);
        offset = end;
    };
    while (offset < source.length) {
        const character = source.charAt(offset);
        if (opened.at(-1)?.delimiter === '`' && character !== '`') {
            renderThrough(offset + 1);
            continue;
        }
        if (offset >= trailingRunStart && (opened.length > 0 || !/[\p{L}\p{N}.,!?)]/u.test(source.charAt(offset - 1)))) break;
        const mathDelimiter = resolveMathDelimiter(source, offset);
        if (mathDelimiter !== null) {
            const contentStart = offset + mathDelimiter.length;
            if (contentStart === source.length) break;
            const closing = MATH_CLOSINGS.get(mathDelimiter) ?? mathDelimiter;
            const end = source.indexOf(closing, contentStart);
            const content = source.slice(contentStart, end < 0 ? source.length : end);
            const isLiteralDollar = mathDelimiter === '$' && (NON_MATH_DOLLAR_PATTERN.test(content) || (end >= 0 && (/\s$/u.test(content) || /\d/u.test(source.charAt(end + 1)) || (end === source.length - 1 && readsAsProse(content)))));
            if (isLiteralDollar || (end < 0 && readsAsProse(content))) {
                renderThrough(contentStart);
                continue;
            }
            if (end >= 0) {
                renderThrough(end + closing.length);
                continue;
            }
            if (!holdMath({ offset, content, display: mathDelimiter === '$$' || mathDelimiter === '\\[' })) renderThrough(source.length);
            break;
        }
        if (character === '\\') {
            if (offset === source.length - 1) break;
            renderThrough(offset + (source.startsWith('$$', offset + 1) ? 1 : 2));
            continue;
        }
        if (character === '<' && isPartialAngleSyntax(source.slice(offset))) break;
        if (character === '!' && offset === source.length - 1 && (offset === 0 || /[\s[]/u.test(source.charAt(offset - 1)))) break;
        const isImage = source.startsWith('![', offset);
        if (isImage || source.startsWith('[[', offset) || source.startsWith('[^', offset)) {
            const span = isImage ? resolveImageSpan(source, offset) : resolveReferenceSpan(source, offset);
            if (span.complete) {
                renderThrough(span.end);
                continue;
            }
            if (span.hold) break;
            renderThrough(isImage ? offset + 2 : source.length);
            continue;
        }
        if (character === '[' && offset !== taskMarkerEnd && !CALLOUT_PATTERN.test(source.slice(offset, offset + 3))) {
            if (nextLabelEnd !== -1 && nextLabelEnd <= offset) nextLabelEnd = source.indexOf(']', offset + 1);
            const labelEnd = nextLabelEnd;
            if (labelEnd < 0) {
                offset += 1;
                continue;
            }
            if (labelEnd === source.length - 1) {
                source = source.slice(0, labelEnd);
                nextLabelEnd = -1;
                trailingRunStart = resolveTrailingRunStart(source);
                offset += 1;
                continue;
            }
            if (source.charAt(labelEnd + 1) === '(') {
                const destinationEnd = findMarkdownDestinationEnd(source, labelEnd + 2);
                if (destinationEnd < 0) {
                    source = source.slice(offset + 1, labelEnd);
                    offset = 0;
                    trailingRunStart = resolveTrailingRunStart(source);
                    nextLabelEnd = source.indexOf(']');
                    taskMarkerEnd = LIST_MARKER_PATTERN.exec(source)?.[0].length ?? -1;
                    continue;
                }
                renderThrough(destinationEnd + 1);
                continue;
            }
        }
        let delimiter = '';
        if (character === '`') delimiter = '`';
        else if (source.startsWith('**', offset)) delimiter = '**';
        else if (source.startsWith('~~', offset)) delimiter = '~~';
        else if (character === '*') delimiter = '*';
        if (!delimiter) {
            renderThrough(offset + 1);
            continue;
        }
        const openedIndex = character === '*' ? opened.findLastIndex((candidate) => candidate.delimiter === delimiter) : opened.at(-1)?.delimiter === delimiter ? opened.length - 1 : -1;
        const opens = openedIndex < 0 && !/^\s?$/u.test(source.charAt(offset + delimiter.length));
        renderThrough(offset + delimiter.length);
        if (openedIndex >= 0) opened.splice(openedIndex, 1);
        else if (opens) opened.push({ delimiter, end: rendered.length });
    }
    while (opened.length > 0 && opened.at(-1)?.end === rendered.length) rendered = rendered.slice(0, -(opened.pop()?.delimiter.length ?? 0));
    return (
        rendered +
        opened
            .reverse()
            .map(({ delimiter }) => delimiter)
            .join('')
    );
};

export { presentStreamingInlineSource };
export type { StreamingMathHold };
