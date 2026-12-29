/* SoAI - Chat feature stream message spinner status activity flags [frontend/assets/ts/features/chat/stream/streamMessageSpinnerStatusActivityFlags.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { syncAttributeValue } from '@core/dom/patching.ts';
import type { MessageSegment } from '@features/chat/message/messageSegments.ts';
import { resolveAssistantMessageParts } from '@features/chat/message/assistantMessageMarkupParts.ts';
import { CONTEXT_COMPACTION_TOOL_LEAF } from '@features/chat/message/contextcompaction/detection.ts';
import { normalizeToolLeafName } from '@features/chat/toolactivity/toolLeafName.ts';
import { WAIT_ACTIVITY_ATTRIBUTE, resolveWaitActivity } from '@features/chat/toolactivity/waitPresentation.ts';
import { STREAM_SPINNER_HAS_LOADING_ACTIVITY_ATTRIBUTE, STREAM_SPINNER_HAS_RUNNING_CONTEXT_COMPACTION_ACTIVITY_ATTRIBUTE, STREAM_SPINNER_HAS_RUNNING_LOADING_ACTIVITY_ATTRIBUTE, STREAM_SPINNER_HAS_RUNNING_WAIT_ACTIVITY_ATTRIBUTE } from '@features/chat/stream/streamMessageSpinnerStatusAttributes.ts';

const resolveStreamingSpinnerActivityAttributes = (segments: readonly MessageSegment[]): Readonly<Record<string, string | null>> => {
    let hasLoadingActivity = false;
    let hasRunningLoadingActivity = false;
    let hasRunningWaitActivity = false;
    let hasRunningContextCompactionActivity = false;
    let waitActivity = null;
    for (const segment of segments) {
        if (segment.type === 'inline_loading_activity') {
            hasLoadingActivity = true;
            if (segment.status === 'running') {
                hasRunningLoadingActivity = true;
            }
            continue;
        }
        if (segment.type === 'inline_tool_activity' && segment.status === 'running') {
            const toolLeafName = normalizeToolLeafName(segment.toolName);
            if (toolLeafName === 'wait') {
                hasRunningWaitActivity = true;
                waitActivity = resolveWaitActivity(segment) ?? waitActivity;
            }
            if (toolLeafName === CONTEXT_COMPACTION_TOOL_LEAF) {
                hasRunningContextCompactionActivity = true;
            }
        }
    }
    return {
        'data-stream-spinner-writing': String(segments.some((segment) => segment.type === 'text' && segment.isStreamingActive === true && segment.value.trim().length > 0)),
        [STREAM_SPINNER_HAS_LOADING_ACTIVITY_ATTRIBUTE]: String(hasLoadingActivity),
        [STREAM_SPINNER_HAS_RUNNING_LOADING_ACTIVITY_ATTRIBUTE]: String(hasRunningLoadingActivity),
        [STREAM_SPINNER_HAS_RUNNING_WAIT_ACTIVITY_ATTRIBUTE]: String(hasRunningWaitActivity),
        [STREAM_SPINNER_HAS_RUNNING_CONTEXT_COMPACTION_ACTIVITY_ATTRIBUTE]: String(hasRunningContextCompactionActivity),
        [WAIT_ACTIVITY_ATTRIBUTE]: waitActivity === null ? null : JSON.stringify(waitActivity)
    };
};

const syncStreamingSpinnerActivityFlags = (messageRoot: HTMLElement, segments: readonly MessageSegment[]): boolean => {
    const actionsElement = resolveAssistantMessageParts(messageRoot)?.actions ?? null;
    if (actionsElement === null) {
        return false;
    }
    let changed = false;
    for (const [attributeName, value] of Object.entries(resolveStreamingSpinnerActivityAttributes(segments))) {
        if (syncAttributeValue(actionsElement, attributeName, value)) {
            changed = true;
        }
    }
    return changed;
};

export { resolveStreamingSpinnerActivityAttributes, syncStreamingSpinnerActivityFlags };
