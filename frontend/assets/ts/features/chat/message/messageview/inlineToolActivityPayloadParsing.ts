/* SoAI - Chat feature inline tool activity payload parsing [frontend/assets/ts/features/chat/message/messageview/inlineToolActivityPayloadParsing.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { clampToolHeaderPreview, resolveToolActivityQueryModel } from '@features/chat/toolactivity/payloadTextParsing.ts';
import { normalizeToolLeafName } from '@features/chat/toolactivity/toolLeafName.ts';
import { tryExtractRecord, tryResolveCompactStringField } from '@features/chat/toolactivity/payloadReaders.ts';
import { resolveInlineToolUrlPreview } from '@features/chat/message/messageview/inlineToolUrlHeaderPreview.ts';
import { resolveToolSpecificHeaderPreview } from '@features/chat/message/messageview/inlineToolHeaderPreviewResolvers.ts';
import { resolveInlineToolErrorMessage } from '@features/chat/message/messageview/inlineToolActivityPresentation.ts';
import { resolveInlineToolFileHeaderPreview } from '@features/chat/message/messageview/inlineToolFileHeaderPreview.ts';
import type { InlineToolActivitySegment } from '@features/chat/message/messageview/types.ts';
import { collapseWhitespace } from '@core/primitives/text.ts';

const resolveToolActivityQueryPreviewText = (payload: JsonValue): string => {
    const queryModel = resolveToolActivityQueryModel(payload);
    if (!queryModel) {
        return '';
    }
    return collapseWhitespace(queryModel.primary);
};

type InlineToolHeaderPreview = { text: string; fileDetail?: true };

const resolveInlineToolHeaderPreview = (segment: InlineToolActivitySegment): InlineToolHeaderPreview => {
    const toolLeafName = normalizeToolLeafName(segment.toolName);
    const errorPreview = segment.status === 'error' ? collapseWhitespace(resolveInlineToolErrorMessage(segment)) : null;
    if (toolLeafName === 'subagent_spawn' && (segment.status === 'completed' || segment.status === 'error')) {
        const subagent = tryExtractRecord(segment.result)?.['subagent'];
        const field = segment.status === 'error' ? 'errorMessage' : 'resultText';
        const outcome = isJsonObject(subagent) ? tryResolveCompactStringField(subagent, field) : null;
        return { text: clampToolHeaderPreview(errorPreview || outcome || '') };
    }
    if (errorPreview !== null) return { text: errorPreview };

    const filePreview = resolveInlineToolFileHeaderPreview(segment, toolLeafName);
    if (filePreview !== null) return { text: filePreview, fileDetail: true };

    const toolSpecificPreview = resolveToolSpecificHeaderPreview(segment, toolLeafName);
    if (toolSpecificPreview !== null) {
        return { text: toolSpecificPreview };
    }

    const urlPreview = resolveInlineToolUrlPreview(segment, toolLeafName);
    if (urlPreview !== null) {
        return { text: urlPreview };
    }

    return { text: segment.inputArguments !== undefined && segment.inputArguments !== null ? resolveToolActivityQueryPreviewText(segment.inputArguments) : '' };
};

const filterArgumentsForCodeDiff = (payload: JsonValue): JsonValue | null => {
    const record = tryExtractRecord(payload);
    if (!record || !('content' in record)) {
        return payload;
    }
    const filtered: JsonObject = {};
    for (const [key, value] of Object.entries(record)) {
        if (key === 'content') {
            continue;
        }
        filtered[key] = value;
    }
    return Object.keys(filtered).length > 0 ? filtered : null;
};

export { filterArgumentsForCodeDiff, resolveInlineToolHeaderPreview };
