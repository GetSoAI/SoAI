/* SoAI - Chat feature tool call output modal rendering [frontend/assets/ts/features/chat/modals/toolcalloutputmodal/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { WEB_SEARCH_FAVICON_PLACEHOLDER_OPTIONS, isCompletedBuiltInWebSearch } from '@features/chat/message/messageview/webSearchFaviconRendering.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { toolResultUsesShellOutputWindow } from '@features/chat/toolactivity/toolLiveResultPolicy.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderStructuredFields } from '@features/chat/message/messageview/inlineToolFieldRendering.ts';
import type { ToolCallOutputModalContentRender, ToolCallOutputModalEscapeDependencies, ToolCallOutputModalToolCall } from '@features/chat/modals/toolcalloutputmodal/types.ts';
import { resolveToolCallOutputPresentation } from '@features/chat/toolactivity/toolOutputPresentation.ts';

const renderToolCallOutputModalContent = (dependencies: ToolCallOutputModalEscapeDependencies, toolCall: ToolCallOutputModalToolCall): ToolCallOutputModalContentRender => {
    const presentation = resolveToolCallOutputPresentation(toolCall);
    const host = {
        escapeHtml: (value: string): string => dependencies.escapeHtml(value),
        escapeAttribute: (value: string): string => dependencies.escapeAttribute(value)
    };
    const result = toolCall['result'];
    const toolName = toTrimmedString(toolCall['tool_name']);
    const searchResults = isCompletedBuiltInWebSearch(toolName, toTrimmedString(toolCall['status'])) ? { arrayPath: ['result', 'results'], glyph: getIconSync('external-link', WEB_SEARCH_FAVICON_PLACEHOLDER_OPTIONS).html } : undefined;
    const rendered = renderStructuredFields(host, presentation.displayRecord, { depth: 0, scrollKeyPrefix: null, path: [], rawOutput: toolResultUsesShellOutputWindow(toolName, result), searchResults });
    const warningText = i18n.t('chat.toolCallOutputModal.outputDisplayLimitNotice');
    const warningHtml = presentation.hasDisplayTruncation ? `<div class="tool-call-output-modal-warning" data-modal-localize="text">${dependencies.escapeHtml(warningText)}</div>` : '';
    const loadMoreTooltip = dependencies.escapeAttribute(i18n.t('chat.toolCallOutputModal.loadMoreLiveHistory'));
    const loadMoreHtml = presentation.nextBeforeLiveSequence === null ? '' : ['<div class="tool-call-output-modal-live-history-actions">', `<button type="button" data-action="tool-call-live-history-load-more" aria-label="${loadMoreTooltip}" data-tooltip="${loadMoreTooltip}" data-modal-localize="aria-label data-tooltip">`, dependencies.escapeHtml(i18n.t('chat.toolCallOutputModal.loadMoreLiveHistory')), '</button>', '</div>'].join('');
    return {
        html: `<div class="tool-call-output-modal-content">${warningHtml}${rendered}${loadMoreHtml}</div>`,
        hasSearchFavicons: searchResults !== undefined,
        copyText: presentation.copyText,
        nextBeforeLiveSequence: presentation.nextBeforeLiveSequence
    };
};

export { renderToolCallOutputModalContent };
