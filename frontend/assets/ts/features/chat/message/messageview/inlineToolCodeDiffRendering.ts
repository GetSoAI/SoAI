/* SoAI - Renders inline code diff entries for tool activity segments [frontend/assets/ts/features/chat/message/messageview/inlineToolCodeDiffRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrimmedString } from '@core/normalize.ts';
import { isArray, isString } from '@core/typeGuards.ts';
import { i18n } from '@core/i18n/index.ts';
import { highlightToHtml } from '@core/syntaxhighlighter/highlightToHtml.ts';
import { resolveToolResultCodeDiffs } from '@features/chat/message/toolActivityCodeDiffs.ts';
import { renderMessageCodeBlock } from '@features/chat/message/messageview/renderMarkdown.ts';
import type { ChatMessageRenderHost, InlineToolActivitySegment } from '@features/chat/message/messageview/types.ts';
import { buildGrepFilesDisplayRecord } from '@features/chat/toolactivity/grepFilesPresentation.ts';
import { resolvePayloadRecord } from '@features/chat/toolactivity/payloadReaders.ts';
import { normalizeToolLeafName } from '@features/chat/toolactivity/toolLeafName.ts';

const renderViewedContentField = (host: ChatMessageRenderHost, content: string, truncated: boolean, scrollKey: string | null): string => {
    const label = truncated ? i18n.t('chat.toolActivity.fileViewPartial') : i18n.t('chat.toolActivity.fileView');
    return `<div class="inline-tool-field inline-tool-field-block" data-field-key="viewed_file_content"><span class="inline-tool-field-key">${host.escapeHtml(label)}:</span>${renderDiffCodeBlock(host, content, scrollKey)}</div>`;
};

const renderDiffCodeBlock = (host: ChatMessageRenderHost, content: string, scrollKey: string | null): string => {
    const highlighted = highlightToHtml(content, 'diff', true);
    const html = scrollKey ? highlighted.replace('<pre ', `<pre data-scroll-key="${host.escapeAttribute(scrollKey)}" `) : highlighted;
    return renderMessageCodeBlock(host, { html, value: content });
};

const renderInlineToolCodeDiffs = (host: ChatMessageRenderHost, segment: InlineToolActivitySegment): { changes: string; viewedFields: string } => {
    const resolvedCodeDiffs = isArray(segment.codeDiffs) && segment.codeDiffs.length > 0 ? segment.codeDiffs : resolveToolResultCodeDiffs(segment.result);
    if (!isArray(resolvedCodeDiffs) || resolvedCodeDiffs.length === 0) {
        const toolName = normalizeToolLeafName(segment.toolName);
        const result = resolvePayloadRecord(segment.result);
        if ((toolName === 'read_file' || toolName === 'read_document') && (segment.status === 'completed' || segment.status === 'running') && result !== null && result['binary'] !== true && result['content_omitted'] !== true && isString(result['content'])) {
            const truncated = result['truncated'] === true || result['content_truncated'] === true || result['content_is_truncated'] === true;
            const content = result['content']
                .replace(/\r\n/g, '\n')
                .split('\n')
                .map((line) => `>${line}`)
                .join('\n');
            return { changes: '', viewedFields: renderViewedContentField(host, content, truncated, `tool:${segment.callId}:result:fields:content`) };
        }
        if (toolName === 'grep_files' && (segment.status === 'completed' || segment.status === 'running') && result !== null && (result['output_mode'] === undefined || result['output_mode'] === 'content')) {
            const matches = buildGrepFilesDisplayRecord(result)?.['matches'];
            if (isString(matches)) return { changes: '', viewedFields: renderViewedContentField(host, matches, result['truncated'] === true, `tool:${segment.callId}:result:fields:matches`) };
        }
        return { changes: '', viewedFields: '' };
    }

    const renderedEntries: string[] = [];
    const viewedFields: string[] = [];
    let viewedTruncated = false;
    let viewedScrollKey: string | null = null;
    const callId = segment.callId.trim();
    for (const [index, codeDiff] of resolvedCodeDiffs.entries()) {
        if (!codeDiff || !isString(codeDiff.diff)) {
            continue;
        }
        const diffValue = codeDiff.diff.replace(/\r\n/g, '\n');
        if (diffValue.trim().length === 0) continue;
        const scrollKey = callId ? `tool:${callId}:diff:${String(index + 1)}` : null;
        if (codeDiff.operation === 'viewed') {
            viewedFields.push(diffValue);
            viewedTruncated = viewedTruncated || codeDiff.truncated === true;
            viewedScrollKey ??= scrollKey;
            continue;
        }
        const stabilizedHtml = renderDiffCodeBlock(host, diffValue, scrollKey);
        const pathValue = toTrimmedString(codeDiff.path);
        const pathHtml = pathValue ? `<span class="inline-tool-code-diff-path">${host.escapeHtml(pathValue)}</span>` : '';
        const truncatedHtml = codeDiff.truncated === true ? `<span class="inline-tool-code-diff-truncated">${host.escapeHtml(i18n.t('chat.toolActivity.diffTruncated'))}</span>` : '';
        renderedEntries.push(`<div class="inline-tool-code-diff-entry">${pathHtml}${truncatedHtml}${stabilizedHtml}</div>`);
    }

    const changes = renderedEntries.length === 0 ? '' : `<div class="inline-tool-code-diffs"><span class="inline-tool-label">${host.escapeHtml(i18n.t('chat.toolActivity.codeDiff'))}:</span>${renderedEntries.join('')}</div>`;
    return { changes, viewedFields: viewedFields.length > 0 ? renderViewedContentField(host, viewedFields.join('\n\n'), viewedTruncated, viewedScrollKey) : '' };
};

export { renderInlineToolCodeDiffs };
