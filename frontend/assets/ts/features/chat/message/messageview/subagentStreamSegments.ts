/* SoAI - Chat feature subagent stream segments [frontend/assets/ts/features/chat/message/messageview/subagentStreamSegments.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isNumber, isString } from '@core/typeGuards.ts';
import { readNonNegativeIntegerOrNullValue } from '@core/types/payloadNumberReaders.ts';
import { isJsonArray, isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { resolveAnchoredAssistantSegments, type AnchoredAssistantActivity } from '@features/chat/message/anchoredAssistantSegments.ts';
import type { InlineToolActivitySegment, MessageSegment, TextSegment } from '@features/chat/message/messageSegments.ts';
import { resolveLatestInlineActivityName } from '@features/chat/message/messageview/inlineActivityName.ts';
import { buildSubagentChildToolSegment } from '@features/chat/message/messageview/subagentToolCallSegments.ts';
import { normalizeToolLeafName } from '@features/chat/toolactivity/toolLeafName.ts';

type SubagentTextBlockSegment = TextSegment & {
    readonly startedAtMs: number;
    readonly blockIndex: number;
    readonly streamOrder: number;
    readonly originalLength: number;
};

type SubagentStreamSegment = SubagentTextBlockSegment | InlineToolActivitySegment;

type SubagentToolResultModel = {
    statusRecord: JsonObject;
    resultText: string;
    streamSegments: MessageSegment[];
    isPreview: boolean;
};

const requireResultRecord = (payload: JsonValue): JsonObject => {
    if (!isJsonObject(payload)) {
        throw new Error('Subagent tool result must be an object.');
    }
    return payload;
};

const requireSubagentRecord = (resultRecord: JsonObject): JsonObject => {
    const subagentValue = resultRecord['subagent'];
    if (!isJsonObject(subagentValue)) {
        throw new Error('Subagent tool result is missing subagent.');
    }
    return subagentValue;
};

const requireSubagentStreamRecord = (resultRecord: JsonObject): JsonObject => {
    const subagentStreamValue = resultRecord['subagentStream'];
    if (!isJsonObject(subagentStreamValue)) {
        throw new Error('Subagent tool result is missing subagent_stream.');
    }
    return subagentStreamValue;
};

const resolveSubagentTextStreamSegments = (streamRecord: JsonObject): SubagentTextBlockSegment[] => {
    const textBlocksValue = streamRecord['textBlocks'];
    if (!isJsonArray(textBlocksValue)) {
        throw new Error('Subagent tool result is missing subagent_stream.text_blocks.');
    }
    const result: SubagentTextBlockSegment[] = [];
    for (const entry of textBlocksValue) {
        if (!isJsonObject(entry)) {
            throw new Error('Subagent tool result contains an invalid text block.');
        }
        const text = entry['text'];
        const startedAtMs = readNonNegativeIntegerOrNullValue(entry['startedAtMs']);
        const blockIndex = readNonNegativeIntegerOrNullValue(entry['blockIndex']);
        const streamOrder = readNonNegativeIntegerOrNullValue(entry['streamOrder']);
        if (!isString(text) || startedAtMs === null || blockIndex === null || streamOrder === null) {
            throw new Error('Subagent tool result contains a text block with invalid fields.');
        }
        const visibleLength = Array.from(text).length;
        const originalLengthValue = entry['originalLength'];
        const originalLength = originalLengthValue === undefined ? visibleLength : readNonNegativeIntegerOrNullValue(originalLengthValue);
        if (originalLength === null || originalLength < visibleLength) {
            throw new Error('Subagent tool result contains a text block with an invalid original length.');
        }
        result.push({
            type: 'text',
            text,
            value: text,
            startedAtMs: startedAtMs,
            blockIndex: blockIndex,
            streamOrder: streamOrder,
            originalLength
        });
    }
    return result;
};

const resolveSubagentSegmentStreamOrder = (segment: SubagentStreamSegment): number => {
    const streamOrder = segment.streamOrder;
    if (!isNumber(streamOrder) || !Number.isInteger(streamOrder) || streamOrder < 0) {
        throw new Error('Subagent stream segment ordering requires stream_order.');
    }
    return streamOrder;
};

const resolveSubagentSegmentStartedAtMs = (segment: SubagentStreamSegment): number => {
    const startedAtMs = segment.startedAtMs;
    if (!isNumber(startedAtMs) || !Number.isFinite(startedAtMs) || startedAtMs < 0) {
        throw new Error('Subagent stream segment ordering requires started_at_ms.');
    }
    return startedAtMs;
};

const compareSubagentTextBlock = (left: SubagentTextBlockSegment, right: SubagentTextBlockSegment): number => {
    if (left.blockIndex !== right.blockIndex) {
        return left.blockIndex - right.blockIndex;
    }
    return left.streamOrder - right.streamOrder;
};

const orderSubagentTextBlocks = (textSegments: SubagentTextBlockSegment[]): SubagentTextBlockSegment[] => {
    const orderedTextSegments = [...textSegments].sort(compareSubagentTextBlock);
    orderedTextSegments.forEach((segment, index) => {
        if (segment.blockIndex !== index) {
            throw new Error('Subagent stream text block indexes must be contiguous starting at 0.');
        }
    });
    return orderedTextSegments;
};

const translatePreviewTextAnchor = (anchor: number, orderedTextSegments: SubagentTextBlockSegment[]): number => {
    let originalStart = 0;
    let visibleStart = 0;
    for (const segment of orderedTextSegments) {
        const visibleLength = Array.from(segment.value).length;
        const originalEnd = originalStart + segment.originalLength;
        if (anchor <= originalEnd) {
            return visibleStart + Math.min(anchor - originalStart, visibleLength);
        }
        originalStart = originalEnd;
        visibleStart += visibleLength;
    }
    return visibleStart;
};

const isTerminalSubagentStatusRecord = (statusRecord: JsonObject): boolean => {
    const statusValue = statusRecord['status'];
    if (!isString(statusValue)) {
        throw new Error('Subagent tool result status must be a string.');
    }
    const normalizedStatus = statusValue.trim();
    if (normalizedStatus === 'accepted' || normalizedStatus === 'running') {
        return false;
    }
    return true;
};

const mergeSubagentStreamSegments = (toolSegments: InlineToolActivitySegment[], textSegments: SubagentTextBlockSegment[], terminal: boolean, isPreview: boolean): MessageSegment[] => {
    const merged: SubagentStreamSegment[] = [...toolSegments, ...textSegments];
    const seenStreamOrders = new Set<number>();
    for (const segment of merged) {
        const streamOrder = resolveSubagentSegmentStreamOrder(segment);
        resolveSubagentSegmentStartedAtMs(segment);
        if (seenStreamOrders.has(streamOrder)) {
            throw new Error('Subagent stream segment ordering requires unique stream_order values.');
        }
        seenStreamOrders.add(streamOrder);
    }
    const orderedTextSegments = orderSubagentTextBlocks(textSegments);
    const activities: AnchoredAssistantActivity[] = toolSegments.map((segment) => ({
        contentIndexBefore: isPreview ? translatePreviewTextAnchor(segment.contentIndexBefore, orderedTextSegments) : segment.contentIndexBefore,
        eventSequence: resolveSubagentSegmentStreamOrder(segment),
        revisionSequence: resolveSubagentSegmentStreamOrder(segment),
        segment
    }));
    return resolveAnchoredAssistantSegments(
        {
            signatureSequence: null,
            text: orderedTextSegments.map((segment) => segment.value).join(''),
            active: false,
            terminal
        },
        activities,
        [],
        null
    );
};

const resolveSubagentToolResultModel = (payload: JsonValue, parentCallId: string, identity: { assistantTurnTimestamp: number; modelVariantIndex: number }): SubagentToolResultModel => {
    const resultRecord = requireResultRecord(payload);
    const subagentRecord = requireSubagentRecord(resultRecord);
    const resultTextValue = subagentRecord['resultText'];
    if (resultTextValue !== null && resultTextValue !== undefined && !isString(resultTextValue)) {
        throw new Error('Subagent tool result has invalid subagent.result_text.');
    }
    const streamRecord = requireSubagentStreamRecord(resultRecord);
    const rawToolCalls = streamRecord['toolCalls'];
    if (!isJsonArray(rawToolCalls)) {
        throw new Error('Subagent tool result is missing subagent_stream.tool_calls.');
    }
    const toolSegments: InlineToolActivitySegment[] = [];
    for (let index = 0; index < rawToolCalls.length; index += 1) {
        const rawToolCall = rawToolCalls[index];
        if (rawToolCall === undefined) {
            throw new Error('Subagent tool result contains an invalid child tool call.');
        }
        toolSegments.push(buildSubagentChildToolSegment(parentCallId, rawToolCall, identity));
    }
    const resultText = isString(resultTextValue) ? resultTextValue : '';
    const textSegments = resolveSubagentTextStreamSegments(streamRecord);
    const isPreview = isJsonObject(streamRecord['preview']);
    return {
        statusRecord: subagentRecord,
        resultText,
        streamSegments: mergeSubagentStreamSegments(toolSegments, textSegments, isTerminalSubagentStatusRecord(subagentRecord), isPreview),
        isPreview
    };
};

const hasSubagentStreamPayload = (payload: JsonValue | undefined): payload is JsonValue => {
    if (!isJsonObject(payload)) {
        return false;
    }
    return isJsonObject(payload['subagent']) && isJsonObject(payload['subagentStream']);
};

const resolveSubagentLatestActivityName = (segment: InlineToolActivitySegment): string | null => {
    if (segment.status !== 'running' || normalizeToolLeafName(segment.toolName) !== 'subagent_spawn' || !hasSubagentStreamPayload(segment.result)) {
        return null;
    }
    return resolveLatestInlineActivityName(resolveSubagentToolResultModel(segment.result, segment.callId, { assistantTurnTimestamp: 0, modelVariantIndex: 0 }).streamSegments);
};

export type { SubagentToolResultModel };
export { hasSubagentStreamPayload, resolveSubagentLatestActivityName, resolveSubagentToolResultModel };
