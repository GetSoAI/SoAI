/* SoAI - Canonical assistant-authored WebUI preview contract helpers [frontend/assets/ts/features/chat/message/enhancers/inlineMultimediaPreviewContract.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrimmedString } from '@core/normalize.ts';
import { collectMarkdownCodeFences } from '@core/richtextrenderer/richTextBlockSyntax.ts';
import { PREVIEW_REFERENCE_TYPES, isContentPreviewReferenceType } from '@features/chat/preview/previewReferenceContract.ts';
import type { ContentPreviewReferenceType } from '@features/chat/contentPreviewContracts.ts';

const PREVIEW_REFERENCE_START = '[[preview:';
const PREVIEW_REFERENCE_TOKEN_PATTERN_SOURCE = String.raw`\[\[preview:(absolute_path|virtual_path|remote_url):((?:[^\[\]|]|\[(?!\[preview:))+)(?:\|((?:[^\[\]]|\[(?!\[preview:))+))?\]\]`;

type PreviewReferenceType = ContentPreviewReferenceType;

interface PreviewReferenceToken {
    type: PreviewReferenceType;
    target: string;
    label: string | null;
    raw: string;
}

interface PreviewReferenceDraft {
    target: string;
    label: string | null;
    raw: string;
}

const PREVIEW_REFERENCE_PATTERN = new RegExp(PREVIEW_REFERENCE_TOKEN_PATTERN_SOURCE, 'g');
const INDENTED_PREVIEW_REFERENCE_LINE_PATTERN = new RegExp(`^([ \\t]{4,})(${PREVIEW_REFERENCE_TOKEN_PATTERN_SOURCE})([ \\t]*)$`);

const isPreviewReferenceType = (value: string): value is PreviewReferenceType => isContentPreviewReferenceType(value);

const buildPreviewReferenceToken = (inputArguments: { type: PreviewReferenceType; target: string; label?: string | null }): string => {
    const target = toTrimmedString(inputArguments.target);
    if (!target) {
        throw new Error('Preview reference target must be non-empty');
    }
    const label = toTrimmedString(inputArguments.label ?? '');
    if (label) {
        return `[[preview:${inputArguments.type}:${target}|${label}]]`;
    }
    return `[[preview:${inputArguments.type}:${target}]]`;
};

const parsePreviewReferenceTokenMatch = (match: RegExpMatchArray): PreviewReferenceToken | null => {
    const type = toTrimmedString(match[1] ?? '');
    const rawTarget = toTrimmedString(match[2] ?? '');
    const target = type === 'remote_url' && /^<https:\/\/[^<>\s]+>$/i.test(rawTarget) ? rawTarget.slice(1, -1) : rawTarget;
    if (!isPreviewReferenceType(type) || !target || /^<[^<>]+>$/.test(target)) {
        return null;
    }
    const label = toTrimmedString(match[3] ?? '');
    return {
        type,
        target,
        label: label ? label : null,
        raw: String(match[0] ?? '')
    };
};

const parseTrailingPreviewReferenceDraft = (value: string): PreviewReferenceDraft | null => {
    const startIndex = value.lastIndexOf(PREVIEW_REFERENCE_START);
    if (startIndex < 0) {
        return null;
    }
    const raw = value.slice(startIndex);
    if (!raw || raw.includes(']]') || raw.includes('\n')) {
        return null;
    }
    const body = raw.slice(PREVIEW_REFERENCE_START.length);
    const firstColon = body.indexOf(':');
    if (firstColon < 0) {
        return {
            target: '',
            label: null,
            raw
        };
    }
    const remainder = body.slice(firstColon + 1);
    const pipeIndex = remainder.indexOf('|');
    const target = toTrimmedString(pipeIndex >= 0 ? remainder.slice(0, pipeIndex) : remainder);
    const label = pipeIndex >= 0 ? toTrimmedString(remainder.slice(pipeIndex + 1)) : '';
    return {
        target,
        label: label ? label : null,
        raw
    };
};

const stripPreviewReferenceTokensForClipboard = (value: string): string => {
    if (!value.includes(PREVIEW_REFERENCE_START)) {
        return value;
    }
    PREVIEW_REFERENCE_PATTERN.lastIndex = 0;
    let result = '';
    let lastIndex = 0;
    for (const match of value.matchAll(PREVIEW_REFERENCE_PATTERN)) {
        const raw = String(match[0] ?? '');
        const matchIndex = match.index;
        if (matchIndex === undefined || !raw) {
            continue;
        }
        const token = parsePreviewReferenceTokenMatch(match);
        if (token === null) {
            continue;
        }
        result += value.slice(lastIndex, matchIndex);
        result += token.target;
        lastIndex = matchIndex + raw.length;
    }
    if (lastIndex <= 0) {
        return value;
    }
    PREVIEW_REFERENCE_PATTERN.lastIndex = 0;
    return `${result}${value.slice(lastIndex)}`;
};

const stripPreviewReferenceTokensForPlainText = (value: string): string => {
    const stripped = stripPreviewReferenceTokensForClipboard(value);
    const trailingDraft = parseTrailingPreviewReferenceDraft(stripped);
    if (trailingDraft === null) {
        return stripped;
    }
    const startIndex = stripped.lastIndexOf(trailingDraft.raw);
    if (startIndex < 0) {
        return stripped;
    }
    return `${stripped.slice(0, startIndex)}${trailingDraft.target}${stripped.slice(startIndex + trailingDraft.raw.length)}`;
};

const normalizeIndentedPreviewReferenceTokenLines = (content: string): string => {
    if (!content.includes(PREVIEW_REFERENCE_START)) return content;
    const fences = collectMarkdownCodeFences(content);
    let fenceIndex = 0;
    let lineStart = 0;
    return content
        .split('\n')
        .map((line) => {
            while ((fences[fenceIndex]?.end ?? Infinity) <= lineStart) fenceIndex += 1;
            const withinFence = (fences[fenceIndex]?.start ?? Infinity) <= lineStart + line.length;
            lineStart += line.length + 1;
            if (withinFence) return line;
            const match = INDENTED_PREVIEW_REFERENCE_LINE_PATTERN.exec(line);
            return match === null ? line : `${match[2] ?? ''}${match[6] ?? ''}`;
        })
        .join('\n');
};

export { PREVIEW_REFERENCE_PATTERN, PREVIEW_REFERENCE_START, PREVIEW_REFERENCE_TOKEN_PATTERN_SOURCE, PREVIEW_REFERENCE_TYPES, buildPreviewReferenceToken, isPreviewReferenceType, normalizeIndentedPreviewReferenceTokenLines, parsePreviewReferenceTokenMatch, parseTrailingPreviewReferenceDraft, stripPreviewReferenceTokensForClipboard, stripPreviewReferenceTokensForPlainText };
export type { PreviewReferenceDraft, PreviewReferenceToken, PreviewReferenceType };
