/* SoAI - Shared syntax token collection [frontend/assets/ts/core/syntaxhighlighter/tokenization.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { clampNumber } from '@core/primitives/clampNumber.ts';
import { safeCloneRegex } from '@core/syntaxhighlighter/regex.ts';
import type { GrammarRule, Token } from '@core/syntaxhighlighter/types.ts';
import { isArray, isNumber } from '@core/typeGuards.ts';

export const shouldDeferCodeTokens = (text: string): boolean => text.length > 65_536;

const sanitizeTokenType = (value: string): string[] => {
    if (!value) {
        return [];
    }
    return String(value)
        .split('.')
        .map((segment) => segment.trim().toLowerCase())
        .filter(Boolean)
        .map((segment) => `token-${segment}`);
};

const isHighlightedDiffRow = (type: string): boolean => type === 'diff.inserted' || type === 'diff.deleted' || type === 'diff.viewed';

const resolveTokenClassName = (token: Token, tokens: readonly Token[], index: number): string => {
    const classes = ['token', ...sanitizeTokenType(token.type)];
    if (isHighlightedDiffRow(token.type)) {
        const previous = tokens[index - 1];
        const next = tokens[index + 1];
        if (previous === undefined || previous.end + 1 !== token.start || !isHighlightedDiffRow(previous.type)) classes.push('token-diff-block-start');
        if (next === undefined || token.end + 1 !== next.start || !isHighlightedDiffRow(next.type)) classes.push('token-diff-block-end');
    }
    return classes.join(' ');
};

const advanceZeroWidthMatch = (regex: RegExp, matchIndex: number, content: string): void => {
    if (regex.lastIndex === matchIndex) {
        regex.lastIndex += (regex.unicode || regex.unicodeSets) && (content.codePointAt(matchIndex) ?? 0) > 0xffff ? 2 : 1;
    }
};

const collectTokens = (content: string, grammar: GrammarRule[]): Token[] => {
    if (!grammar || !isArray(grammar) || grammar.length === 0) {
        return [];
    }
    const tokens: Token[] = [];

    grammar.forEach((rule) => {
        if (!rule?.regex) {
            return;
        }
        const regex = safeCloneRegex(rule.regex);
        let match: RegExpExecArray | null;
        let guard = 0;
        while ((match = regex.exec(content)) !== null) {
            guard += 1;
            if (guard > content.length + 1) {
                break;
            }

            let value = match[0];
            let startIndex = match.index;

            if (isNumber(rule.group) && rule.group >= 0) {
                const groupValue = match[rule.group];
                if (!groupValue) {
                    advanceZeroWidthMatch(regex, match.index, content);
                    continue;
                }
                const offset = value.indexOf(groupValue);
                if (offset < 0) {
                    advanceZeroWidthMatch(regex, match.index, content);
                    continue;
                }
                startIndex = match.index + offset;
                value = groupValue;
            }

            const endIndex = startIndex + value.length;
            if (endIndex <= startIndex) {
                advanceZeroWidthMatch(regex, match.index, content);
                continue;
            }

            tokens.push({
                start: startIndex,
                end: endIndex,
                type: rule.type ?? '',
                priority: Number.isFinite(rule.priority) ? rule.priority : 0
            });

            if (rule.once) {
                break;
            }

            advanceZeroWidthMatch(regex, match.index, content);
        }
    });

    tokens.sort((firstValue, secondValue) => {
        if (firstValue.start !== secondValue.start) {
            return firstValue.start - secondValue.start;
        }
        if (firstValue.priority !== secondValue.priority) {
            return secondValue.priority - firstValue.priority;
        }
        const aLength = firstValue.end - firstValue.start;
        const bLength = secondValue.end - secondValue.start;
        return bLength - aLength;
    });

    const filtered: Token[] = [];
    let cursor = -1;
    tokens.forEach((token) => {
        if (token.start >= cursor) {
            filtered.push(token);
            cursor = token.end;
        }
    });

    return filtered;
};

type UnfinishedSpan = { opening: string; closing: string; singleLine?: boolean };

const UNFINISHED_SPANS: readonly UnfinishedSpan[] = [
    { opening: '/*', closing: '*/' },
    { opening: '<!--', closing: '-->' },
    { opening: '"""', closing: '"""' },
    { opening: "'''", closing: "'''" },
    { opening: '`', closing: '`' },
    { opening: '"', closing: '"', singleLine: true },
    { opening: "'", closing: "'", singleLine: true }
];

const isSpanOpen = (content: string, { opening, closing, singleLine }: UnfinishedSpan): boolean => {
    if (opening !== closing) return content.lastIndexOf(opening) > content.lastIndexOf(closing);
    const scope = singleLine === true ? content.slice(content.lastIndexOf('\n') + 1) : content;
    return scope.split(opening).length % 2 === 0;
};

const collectUnfinishedTokens = (content: string, grammar: GrammarRule[]): Token[] => {
    let unfinishedStart = content.length;
    let tokens: Token[] | null = null;
    for (const span of UNFINISHED_SPANS) {
        if (!isSpanOpen(content, span)) continue;
        const completedTokens = collectTokens(content + span.closing, grammar);
        const lastToken = completedTokens.at(-1);
        if (lastToken === undefined || lastToken.end <= content.length || lastToken.start >= unfinishedStart || !content.startsWith(span.opening, lastToken.start)) continue;
        unfinishedStart = lastToken.start;
        tokens = completedTokens;
    }
    return tokens?.map((token) => (token.end > content.length ? { ...token, end: content.length } : token)) ?? collectTokens(content, grammar);
};

const visitTokenSegments = (text: string, tokens: readonly Token[], emit: (segment: string, className: string | null) => void, from = 0, to = text.length): void => {
    let first = 0;
    let limit = tokens.length;
    while (first < limit) {
        const middle = Math.floor((first + limit) / 2);
        if ((tokens[middle]?.end ?? 0) <= from) first = middle + 1;
        else limit = middle;
    }
    let cursor = from;
    for (let index = first; index < tokens.length; index += 1) {
        const token = tokens[index];
        if (!token || token.start >= to) break;
        const rawStart = Number.isFinite(token?.start) ? token.start : 0;
        const rawEnd = Number.isFinite(token?.end) ? token.end : rawStart;
        const start = clampNumber(rawStart, from, to);
        const end = clampNumber(rawEnd, start, to);
        if (cursor < start) emit(text.slice(cursor, start), null);
        if (end > start) emit(text.slice(start, end), resolveTokenClassName(token, tokens, index));
        cursor = Math.max(cursor, end);
    }
    if (cursor < to) emit(text.slice(cursor, to), null);
};

export { visitTokenSegments, collectTokens, collectUnfinishedTokens, resolveTokenClassName, sanitizeTokenType };
