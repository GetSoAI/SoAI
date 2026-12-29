/* SoAI - Inline tool activity detail rendering [frontend/assets/ts/features/chat/message/messageview/inlineToolActivityDetails.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { canStopShellActivity } from '@features/chat/message/messageview/subagentToolCallSegments.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { readSpeechSetupFailure } from '@core/speechsetup/failure.ts';
import { i18n } from '@core/i18n/index.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { renderLabelAttributes } from '@core/security/public.ts';
import { formatCompactDurationFromMs } from '@core/primitives/duration.ts';
import { isEpochMsNumber } from '@core/time/epochMs.ts';
import { isJsonValue, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { INLINE_ACTIVITY_DETAILS_SIGNATURE_ATTRIBUTE } from '@features/chat/message/inlineActivityDetailsIdentity.ts';
import { renderInlineToolDisclosure } from '@features/chat/message/inlineToolDisclosure.ts';
import { CONTEXT_COMPACTION_TOOL_LEAF, isManualContextCompactionCallId, isRemovedContextCompactionResult } from '@features/chat/message/contextcompaction/detection.ts';
import { renderContextCompactionToolResult } from '@features/chat/message/contextcompaction/resultRendering.ts';
import { renderToolOutputAction } from '@features/chat/message/messageview/toolOutputAction.ts';
import { renderInlineToolCodeDiffs } from '@features/chat/message/messageview/inlineToolCodeDiffRendering.ts';
import { resolveInlineToolActivityPresentation, resolveInlineToolStatusSummaryText, resolveInlineToolErrorMessage, type InlineToolActivityPresentation } from '@features/chat/message/messageview/inlineToolActivityPresentation.ts';
import { filterArgumentsForCodeDiff } from '@features/chat/message/messageview/inlineToolActivityPayloadParsing.ts';
import { renderInlineToolSection, renderToolActivityQuery, renderToolActivityResult } from '@features/chat/message/messageview/inlineToolActivityPayloadRendering.ts';
import { renderFieldPre, renderStructuredFields } from '@features/chat/message/messageview/inlineToolFieldRendering.ts';
import { resolveSubagentToolResultModel } from '@features/chat/message/messageview/subagentStreamSegments.ts';
import type { ChatMessageRenderHost, InlineToolActivitySegment, MessageSegment } from '@features/chat/message/messageview/types.ts';
import { resolveInlineActivityDetailsSignature } from '@features/chat/message/messageSegmentSignatures.ts';
import { resolvePayloadRecord } from '@features/chat/toolactivity/payloadReaders.ts';
import { truncatePlanWriteResultPayload } from '@features/chat/toolactivity/toolOutputPresentation.ts';
import { resolveAssistantVariantIdentity, type AssistantVariantIdentity } from '@core/chat/assistantIdentity.ts';

type TimelineMarkupRenderer = (segments: MessageSegment[]) => string;

const renderInlineToolStatusSummary = (host: ChatMessageRenderHost, segment: InlineToolActivitySegment): string => {
    return `<div class="inline-tool-result-meta inline-tool-status-summary">${host.escapeHtml(resolveInlineToolStatusSummaryText(segment))}</div>`;
};

const omitSubagentOutputFields = (record: JsonObject): JsonObject => {
    const filtered: JsonObject = {};
    for (const [key, value] of Object.entries(record)) {
        if (key === 'result_text' || key === 'resultText' || key === 'output') {
            continue;
        }
        filtered[key] = value;
    }
    return filtered;
};

const formatSubagentDurationLabel = (durationMs: number): string => {
    const safe = Number.isFinite(durationMs) ? Math.max(0, Math.floor(durationMs)) : 0;
    if (safe < 1000) {
        return `${String(safe)}ms`;
    }
    return formatCompactDurationFromMs(safe);
};

const formatEpochMsLabel = (epochMs: number): string => {
    return i18n.formatDate(new Date(epochMs), {
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit'
    });
};

const humanizeSubagentStatusRecord = (record: JsonObject): JsonObject => {
    const source = omitSubagentOutputFields(record);
    const mapped: JsonObject = {};
    for (const [key, value] of Object.entries(source)) {
        if (key === 'duration_ms' && typeof value === 'number' && Number.isFinite(value)) {
            mapped['duration'] = formatSubagentDurationLabel(value);
            continue;
        }
        if (key.endsWith('_at_ms') && typeof value === 'number' && isEpochMsNumber(value)) {
            const nextKey = key.slice(0, Math.max(0, key.length - 3));
            mapped[nextKey] = formatEpochMsLabel(value);
            continue;
        }
        mapped[key] = value;
    }
    return mapped;
};

const renderSubagentStream = (renderTimelineMarkup: TimelineMarkupRenderer, streamSegments: MessageSegment[]): string => {
    if (streamSegments.length === 0) {
        return '';
    }
    return renderTimelineMarkup(streamSegments);
};

const resolveInlineToolAssistantVariantIdentity = (segment: InlineToolActivitySegment): AssistantVariantIdentity | null => {
    return resolveAssistantVariantIdentity({
        assistantTurnTimestamp: segment.assistantTurnAtMs,
        modelVariantIndex: segment.modelVariantIndex
    });
};

const renderRemoveCompactionBoundaryAction = (host: ChatMessageRenderHost, segment: InlineToolActivitySegment, assistantIdentity: AssistantVariantIdentity | null): string => {
    if (segment.status !== 'completed' || assistantIdentity === null || !isManualContextCompactionCallId(segment.callId) || isRemovedContextCompactionResult(segment.result)) {
        return '';
    }
    const label = i18n.t('chat.toolActivity.removeCompactionBoundary');
    const actionAttr = host.escapeAttribute(CHAT_ACTIONS.REMOVE_COMPACTION_BOUNDARY);
    const callIdAttr = host.escapeAttribute(segment.callId);
    const assistantTurnAttr = host.escapeAttribute(String(assistantIdentity.assistantTurnTimestamp));
    const modelVariantAttr = host.escapeAttribute(String(assistantIdentity.modelVariantIndex));
    const disabledAttr = host.isCurrentConversationExecuting() ? ' disabled aria-disabled="true"' : '';
    const button = `<button type="button" class="ui-button ui-button--sm ui-variant-neutral" data-action="${actionAttr}" data-call-id="${callIdAttr}" data-assistant-turn-ts="${assistantTurnAttr}" data-model-variant-index="${modelVariantAttr}" aria-label="${host.escapeAttribute(label)}" data-tooltip="${host.escapeAttribute(label)}"${disabledAttr}>${host.escapeHtml(label)}</button>`;
    return `<div class="inline-tool-detail-actions">${button}</div>`;
};

const renderStopShellAction = (host: ChatMessageRenderHost, segment: InlineToolActivitySegment, assistantIdentity: AssistantVariantIdentity | null): string => {
    if (!canStopShellActivity(segment) || assistantIdentity === null) {
        return '';
    }
    const label = i18n.t('chat.toolActivity.stopShell');
    const actionAttr = host.escapeAttribute(CHAT_ACTIONS.STOP_SHELL);
    const callIdAttr = host.escapeAttribute(segment.callId);
    const assistantTurnAttr = host.escapeAttribute(String(assistantIdentity.assistantTurnTimestamp));
    const modelVariantAttr = host.escapeAttribute(String(assistantIdentity.modelVariantIndex));
    const button = [`<button type="button" class="ui-button ui-button--sm ui-variant-neutral" data-action="${actionAttr}"`, ` data-call-id="${callIdAttr}" data-assistant-turn-ts="${assistantTurnAttr}"`, ` data-model-variant-index="${modelVariantAttr}" aria-label="${host.escapeAttribute(label)}"`, ` data-tooltip="${host.escapeAttribute(label)}">${host.escapeHtml(label)}</button>`].join('');
    return `<div class="inline-tool-detail-actions">${button}</div>`;
};

const renderToolPathAction = (host: ChatMessageRenderHost, toolName: string, segment: InlineToolActivitySegment): string => {
    if (segment.status !== 'completed') return '';
    const pathKey = toolName === 'read_video' ? 'source_path' : 'path';
    const isDirectory = toolName === 'list_dir';
    if (!['list_dir', 'read_file', 'read_image', 'read_audio', 'read_video', 'read_document'].includes(toolName)) return '';
    const result = resolvePayloadRecord(segment.result);
    const request = resolvePayloadRecord(segment.inputArguments);
    if (result === null || request?.['url'] || request?.['file_id'] || request?.['document_id']) return '';
    const path = toTrimmedString(result[pathKey]) || toTrimmedString(request?.['file_path']);
    if (!path || /^[a-z][a-z0-9+.-]*:\/\//iu.test(path)) return '';
    const label = isDirectory ? i18n.t('chat.toolActivity.goToFolder') : i18n.t('chat.inlinePreviews.typeLabel.preview');
    const action = isDirectory ? CHAT_ACTIONS.OPEN_INLINE_LOCAL_FOLDER : CHAT_ACTIONS.OPEN_SOAI_PATH_PREVIEW;
    const pathAttribute = isDirectory ? 'data-soai-tool-folder-path' : 'data-soai-tool-file-path';
    return `<div class="inline-tool-detail-actions inline-tool-result-primary inline-tool-file-preview"><span class="inline-tool-field-value" dir="auto">${host.escapeHtml(path)}</span><button type="button" class="ui-button ui-button--sm ui-variant-neutral" data-action="${host.escapeAttribute(action)}" ${pathAttribute}="${host.escapeAttribute(path)}" ${renderLabelAttributes(label).html}>${host.escapeHtml(label)}</button></div>`;
};

const renderInlineToolDetails = (host: ChatMessageRenderHost, segment: InlineToolActivitySegment, renderTimelineMarkup: TimelineMarkupRenderer, resolvedPresentation: InlineToolActivityPresentation | null = null, detailsSignature: string = resolveInlineActivityDetailsSignature({ ...segment, collapsed: false }, host.nowMs())): string => {
    const callId = segment.callId;
    const trimmedCallId = callId.trim();
    const presentation = resolvedPresentation ?? resolveInlineToolActivityPresentation(segment);
    const toolLeafName = presentation.toolLeafName;
    const assistantIdentity = resolveInlineToolAssistantVariantIdentity(segment);
    const isPlanWrite = presentation.isPlanWrite;
    const isSubagentSpawn = presentation.isSubagentSpawn;
    const suppressResult = presentation.suppressResult;
    const { changes: codeDiffsHtml, viewedFields } = renderInlineToolCodeDiffs(host, segment);

    let promptHtml = '';
    let argumentsHtml = '';
    const inputArguments = codeDiffsHtml && segment.inputArguments != null ? filterArgumentsForCodeDiff(segment.inputArguments) : segment.inputArguments;
    if (inputArguments != null) {
        const queryHtml = renderToolActivityQuery(host, callId, inputArguments);
        if (queryHtml) {
            if (isSubagentSpawn && inputArguments != null) {
                const argumentsRecord = resolvePayloadRecord(inputArguments);
                const taskValue = argumentsRecord ? toTrimmedString(argumentsRecord['task']) : '';
                const contextValue = argumentsRecord ? toTrimmedString(argumentsRecord['context']) : '';
                const shouldShowPrompt = taskValue.length > 0 || contextValue.length > 0;
                if (shouldShowPrompt) {
                    const additionalContextLabel = i18n.t('chat.toolActivity.subagentAdditionalContext');
                    const promptText = contextValue ? `${taskValue}\n\n${additionalContextLabel}\n${contextValue}` : taskValue;
                    const promptScrollKey = trimmedCallId ? `tool:${trimmedCallId}:subagent:prompt:fields:prompt` : null;
                    const promptLabel = i18n.t('chat.toolActivity.subagentPrompt');
                    promptHtml = renderInlineToolSection(host, 'inline-tool-subagent-prompt', promptLabel, renderFieldPre(host, promptText, promptScrollKey, null, true));
                    const remainingArgumentsRecord = argumentsRecord ? Object.fromEntries(Object.entries(argumentsRecord).filter(([key]) => key !== 'task' && key !== 'context')) : null;
                    const remainingQueryHtml = remainingArgumentsRecord && Object.keys(remainingArgumentsRecord).length > 0 ? renderToolActivityQuery(host, callId, remainingArgumentsRecord) : '';
                    argumentsHtml = remainingQueryHtml ? `<div class="inline-tool-args">${remainingQueryHtml}</div>` : '';
                } else {
                    argumentsHtml = `<div class="inline-tool-args">${queryHtml}</div>`;
                }
            } else if ((presentation.hasResult || codeDiffsHtml || viewedFields) && !isPlanWrite && toolLeafName !== CONTEXT_COMPACTION_TOOL_LEAF) {
                argumentsHtml = renderInlineToolDisclosure(host, 'request', 'inline-tool-args', i18n.t('chat.toolActivity.request'), queryHtml);
            } else {
                argumentsHtml = `<div class="inline-tool-args">${queryHtml}</div>`;
            }
        }
    }

    let resultHtml = '';
    let subagentStatusHtml = '';
    const previewActionHtml = renderToolPathAction(host, toolLeafName, segment);
    const isCompletedOrRunning = segment.status === 'completed' || segment.status === 'running';
    const canRenderResult = isCompletedOrRunning || (segment.status === 'error' && readSpeechSetupFailure(resolvePayloadRecord(segment.result)) !== null);
    if (!suppressResult && segment.result !== undefined && (canRenderResult || isSubagentSpawn)) {
        const resultPayload = isPlanWrite ? truncatePlanWriteResultPayload(segment.result) : segment.result;
        if (toolLeafName === CONTEXT_COMPACTION_TOOL_LEAF && isCompletedOrRunning) {
            resultHtml = renderContextCompactionToolResult(host, callId, resultPayload) ?? renderToolActivityResult(host, callId, resultPayload, { toolLeafName, requestPayload: segment.inputArguments });
        } else if (!isSubagentSpawn && canRenderResult) {
            resultHtml = renderToolActivityResult(host, callId, resultPayload, { toolLeafName, requestPayload: segment.inputArguments, completedToolName: segment.status === 'completed' ? segment.toolName : undefined, primaryActionHtml: previewActionHtml, fileViewHtml: viewedFields, codeDiffRendered: codeDiffsHtml.length > 0 });
        } else if (isSubagentSpawn) {
            try {
                if (assistantIdentity === null) {
                    throw new Error('Subagent tool activity requires assistantTurnTimestamp and modelVariantIndex.');
                }
                const subagentResultPayload: JsonValue = isJsonValue(resultPayload) ? resultPayload : null;
                const { statusRecord, streamSegments } = resolveSubagentToolResultModel(subagentResultPayload, trimmedCallId, {
                    assistantTurnTimestamp: assistantIdentity.assistantTurnTimestamp,
                    modelVariantIndex: assistantIdentity.modelVariantIndex
                });
                const statusFields = renderStructuredFields(host, humanizeSubagentStatusRecord(statusRecord), { depth: 0, scrollKeyPrefix: trimmedCallId ? `tool:${trimmedCallId}:subagent:status:fields` : null, path: [] });
                const statusLabel = i18n.t('chat.toolActivity.subagentStatus');
                const statusWarning = statusRecord['status'] === 'max_iterations' ? i18n.t('chat.toolActivity.subagentIterationLimit') : '';
                subagentStatusHtml = statusFields ? renderInlineToolDisclosure(host, 'subagent-status', 'inline-tool-subagent-status', statusLabel, statusFields, statusWarning) : '';
                const streamLabel = i18n.t('chat.toolActivity.subagentStream');
                const activityMarkup = renderSubagentStream(renderTimelineMarkup, streamSegments);
                const streamContent = activityMarkup ? `<div class="inline-tool-subagent-stream-timeline">${activityMarkup}</div>` : '';
                const streamHtml = streamContent ? renderInlineToolSection(host, 'inline-tool-subagent-stream', streamLabel, streamContent) : '';
                resultHtml = streamHtml ? `<div class="inline-tool-result"><div class="inline-tool-result-meta inline-tool-subagent-result-meta">${streamHtml}</div></div>` : '';
            } catch (error) {
                if (segment.status !== 'error') {
                    throw ensureError(error);
                }
            }
        }
    }

    if (!resultHtml && viewedFields) {
        resultHtml = `<div class="inline-tool-result"><div class="inline-tool-result-primary inline-tool-result-primary-file-view">${viewedFields}</div>${previewActionHtml}</div>`;
    }
    const boundaryActionHtml = toolLeafName === CONTEXT_COMPACTION_TOOL_LEAF ? renderRemoveCompactionBoundaryAction(host, segment, assistantIdentity) : '';
    const stopShellActionHtml = toolLeafName === 'shell' ? renderStopShellAction(host, segment, assistantIdentity) : '';
    const outputAction = renderToolOutputAction(host, segment);
    const truncationHtml = outputAction ? `<div class="inline-tool-output-truncated">${outputAction}</div>` : '';

    let errorHtml = '';
    if (segment.status === 'error' && segment.error) {
        const errorLabel = i18n.t('chat.toolActivity.error');
        errorHtml = renderInlineToolSection(host, 'inline-tool-error', errorLabel, ` ${host.escapeHtml(resolveInlineToolErrorMessage(segment))}`);
    }
    const statusSummaryHtml = promptHtml || argumentsHtml || codeDiffsHtml || truncationHtml || resultHtml || boundaryActionHtml || stopShellActionHtml || previewActionHtml || errorHtml || subagentStatusHtml ? '' : renderInlineToolStatusSummary(host, segment);

    const detailsKey = trimmedCallId ? `tool:${trimmedCallId}:details` : '';
    const signatureAttr = ` ${INLINE_ACTIVITY_DETAILS_SIGNATURE_ATTRIBUTE}="${host.escapeAttribute(detailsSignature)}"`;
    const detailsAttr = detailsKey ? ` data-scroll-key="${host.escapeAttribute(detailsKey)}"` : '';
    return `<div class="inline-activity-details ui-recessed-surface"${signatureAttr}${detailsAttr}>${codeDiffsHtml}${promptHtml}${resultHtml}${resultHtml ? '' : previewActionHtml}${argumentsHtml}${truncationHtml}${boundaryActionHtml}${stopShellActionHtml}${errorHtml}${subagentStatusHtml}${statusSummaryHtml}</div>`;
};

export { renderInlineToolDetails };
