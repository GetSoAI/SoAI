/* SoAI - Literal context boundaries for streamed rich text [frontend/assets/ts/core/richtextrenderer/streamingLiteralRanges.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { collectMarkdownCodeFences } from '@core/richtextrenderer/richTextBlockSyntax.ts';

type StreamingLiteralRange = { start: number; end: number; type: 'fence' | 'inline' };

const collectStreamingLiteralRanges = (source: string, mode: 'streaming' | 'finalized' = 'streaming'): StreamingLiteralRange[] => {
    const ranges: StreamingLiteralRange[] = [];
    const missingClosings = new Set<string>();
    const fences = collectMarkdownCodeFences(source);
    let fenceIndex = 0;
    let offset = 0;
    while (offset < source.length) {
        const fence = fences[fenceIndex];
        if (fence !== undefined && offset === fence.start) {
            ranges.push({ start: fence.start, end: fence.end, type: 'fence' });
            offset = fence.end;
            fenceIndex += 1;
            continue;
        }
        let opening = '';
        let closing = '';
        if (source.charAt(offset) === '`') opening = closing = '`';
        else if (source.startsWith('$$', offset)) opening = closing = '$$';
        else if (source.charAt(offset) === '$') opening = closing = '$';
        else if (source.startsWith('\\[', offset)) {
            opening = '\\[';
            closing = '\\]';
        } else if (source.startsWith('\\(', offset)) {
            opening = '\\(';
            closing = '\\)';
        } else if (source.startsWith('[[', offset)) {
            opening = '[[';
            closing = ']]';
        } else if (source.startsWith('[^', offset)) {
            opening = '[^';
            closing = ']';
        }
        if (opening) {
            const nextClosing = missingClosings.has(closing) ? -1 : source.indexOf(closing, offset + opening.length);
            const segmentEnd = fence?.start ?? source.length;
            const closingStart = nextClosing >= segmentEnd ? -1 : nextClosing;
            if (closingStart < 0) {
                if (nextClosing < 0) missingClosings.add(closing);
                if (mode === 'finalized') {
                    offset += opening.length;
                    continue;
                }
            }
            let end = closingStart < 0 ? segmentEnd : closingStart + closing.length;
            const literalSource = opening === '$' || opening === '`' ? source.slice(offset, end) : '';
            const boundary = opening === '$' ? literalSource.indexOf('\n') : opening === '`' ? (/\n[\t ]*\n/u.exec(literalSource)?.index ?? -1) : -1;
            if (boundary >= 0) end = offset + boundary;
            if (mode === 'finalized' && (closingStart < 0 || end !== closingStart + closing.length)) {
                offset += opening.length;
                continue;
            }
            ranges.push({ start: offset, end, type: 'inline' });
            offset = end;
        } else {
            offset += 1;
        }
    }
    return ranges;
};

export { collectStreamingLiteralRanges };
