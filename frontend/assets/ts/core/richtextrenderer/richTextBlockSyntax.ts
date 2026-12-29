/* SoAI - Canonical rich-text block syntax recognition [frontend/assets/ts/core/richtextrenderer/richTextBlockSyntax.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

type MarkdownCodeFence = { start: number; end: number; bodyStart: number; bodyEnd: number; languageHint: string; closed: boolean };

const matchCodeFenceOpening = (line: string): RegExpExecArray | null => {
    const marker = /^[\t ]*(`{3,}|~{3,})(.*)$/u.exec(line);
    if (marker !== null) return marker[1]?.startsWith('~') || !marker[2]?.includes('`') ? marker : null;

    const legacyStart = line.indexOf('```');
    if (legacyStart < 0) return null;
    return /^(`{3,})([^`\r\n]*)$/u.exec(line.slice(legacyStart));
};

const collectMarkdownCodeFences = (source: string): MarkdownCodeFence[] => {
    const fences: MarkdownCodeFence[] = [];
    let open: { start: number; bodyStart: number; languageHint: string; marker: string } | null = null;
    let lineStart = 0;
    while (lineStart < source.length) {
        const newline = source.indexOf('\n', lineStart);
        const lineEnd = newline < 0 ? source.length : newline;
        const line = source.slice(lineStart, lineEnd).replace(/\r$/u, '');
        if (open === null) {
            const opening = matchCodeFenceOpening(line);
            if (opening !== null) {
                const marker = opening[1] ?? '';
                const start = line.indexOf(marker);
                open = { start: lineStart + start, bodyStart: newline < 0 ? lineEnd : lineEnd + 1, languageHint: opening[2] ?? '', marker };
            }
        } else {
            const delimiter = line.trim();
            if (delimiter.startsWith(open.marker) && !delimiter.replaceAll(open.marker.charAt(0), '')) {
                fences.push({ start: open.start, end: lineEnd, bodyStart: open.bodyStart, bodyEnd: lineStart, languageHint: open.languageHint, closed: true });
                open = null;
            }
        }
        lineStart = lineEnd + 1;
    }
    if (open !== null) fences.push({ start: open.start, end: source.length, bodyStart: open.bodyStart, bodyEnd: source.length, languageHint: open.languageHint, closed: false });
    return fences;
};

const normalizeListIndentation = (line: string): string => line.replace(/^\s+(?=(?:\d+\.\s+|[*\-+]\s+))/u, '');

const isCodeFenceLine = (line: string): boolean => matchCodeFenceOpening(line) !== null;

const matchHeadingLine = (line: string): RegExpExecArray | null => /^(#{1,6})\s+(.+)$/u.exec(line);

const matchTaskListLine = (line: string): RegExpExecArray | null => /^\s*[*\-+]\s+\[([ xX])\]\s+(.+)$/u.exec(line);

const isTaskListDraftLine = (line: string): boolean => /^\s*[-+*]\s+\[[ xX]?\]?\s*$/u.test(line);

const matchUnorderedListLine = (line: string): RegExpExecArray | null => /^\s*[*\-+]\s+(.+)$/u.exec(line);

const matchOrderedListLine = (line: string): RegExpExecArray | null => /^\s*(\d+)\.\s+(.+)$/u.exec(line);

const matchBlockquoteLine = (line: string): RegExpExecArray | null => /^>\s*(.*)$/u.exec(line);

const isHorizontalRuleLine = (line: string): boolean => /^(?:---+|\*\*\*+|___+)\s*$/u.test(line.trim());

const isCompleteTableRow = (row: string): boolean => {
    const trimmed = row.trim();
    return trimmed.startsWith('|') && trimmed.endsWith('|') && trimmed.length > 1;
};

const isStreamingTableRow = (row: string): boolean => {
    const trimmed = row.trim();
    return trimmed.startsWith('|') && trimmed.length > 1;
};

const isTableRowStartLine = (row: string): boolean => row.trim().startsWith('|');

const isTableSeparatorRow = (row: string): boolean => /^\|[-:\s|]+\|$/u.test(row.trim());

export { normalizeListIndentation, collectMarkdownCodeFences, isCodeFenceLine, isCompleteTableRow, isHorizontalRuleLine, isStreamingTableRow, isTableRowStartLine, isTableSeparatorRow, isTaskListDraftLine, matchBlockquoteLine, matchHeadingLine, matchOrderedListLine, matchTaskListLine, matchUnorderedListLine };
export type { MarkdownCodeFence };
