/* SoAI - Consecutive tool activity presentation [frontend/assets/ts/features/chat/message/activityGroups.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ActivityGroupSummary } from '@features/chat/message/messageview/types.ts';
import type { InlineToolActivitySegment, MessageSegment } from '@features/chat/message/messageSegments.ts';
import { resolveInlineToolHeaderPreview } from '@features/chat/message/messageview/inlineToolActivityPayloadParsing.ts';
import { stripTrailingPreviewDot } from '@features/chat/message/messageview/inlineActivityText.ts';
import { normalizeToolLeafName } from '@features/chat/toolactivity/toolLeafName.ts';
import { resolveGeneratedImagePresentation } from '@features/chat/toolactivity/generatedImagePresentation.ts';

const independentHeaders = new Set(['subagent_spawn', 'wait', 'context_compaction', 'ask_user']);

interface ActivityGroup {
    calls: InlineToolActivitySegment[];
    rows: MessageSegment[];
    endIndex: number;
}

export const collectActivityGroup = (segments: readonly MessageSegment[], index: number): ActivityGroup | null => {
    const first = segments[index];
    if (first?.type !== 'inline_tool_activity' || independentHeaders.has(normalizeToolLeafName(first.toolName))) return null;
    const group: ActivityGroup = { calls: [], rows: [], endIndex: index };
    for (let position = index; position < segments.length; position++) {
        const segment = segments[position];
        if (!segment) break;
        if (segment.type === 'text' && segment.isStreamingActive !== true && !segment.value.trim()) continue;
        if (segment.type === 'inline_tool_activity' && segment.toolName === first.toolName && !resolveGeneratedImagePresentation(segment)) group.calls.push(segment);
        else if (segment.type !== 'inline_processing_activity') break;
        group.rows.push(segment);
        group.endIndex = position;
    }
    return group.calls.length > 1 ? group : null;
};

const resolveGroupTiming = (calls: readonly InlineToolActivitySegment[], running: boolean): Pick<InlineToolActivitySegment, 'startedAtMs' | 'durationMs'> => {
    let startedAtMs = Number.POSITIVE_INFINITY;
    let endedAtMs = calls.at(-1)?.followedAtMs ?? 0;
    for (const call of calls) {
        if (call.startedAtMs === undefined) continue;
        startedAtMs = Math.min(startedAtMs, call.startedAtMs);
        endedAtMs = Math.max(endedAtMs, call.startedAtMs + (call.durationMs ?? 0));
    }
    if (!Number.isFinite(startedAtMs)) return {};
    return running ? { startedAtMs } : { durationMs: endedAtMs - startedAtMs };
};

export const summarizeActivities = (calls: readonly InlineToolActivitySegment[]): ActivityGroupSummary => {
    const first = calls[0];
    if (!first) throw new Error('Empty tool activity group');
    let running = calls.at(-1)?.followedAtMs === null;
    let completed = false;
    let cancelled = false;
    let failed = false;
    let memberExpanded = false;
    const labels = new Set<string>();
    for (const call of calls) {
        running ||= call.status === 'running' || call.status === 'pending';
        completed ||= call.status === 'completed';
        cancelled ||= call.status === 'cancelled';
        failed ||= call.status === 'error';
        memberExpanded ||= !call.collapsed;
        const preview = resolveInlineToolHeaderPreview(call);
        const label = (preview.fileDetail ? preview.text : stripTrailingPreviewDot(preview.text)).trim();
        if (label) labels.add(label);
    }
    const segment: InlineToolActivitySegment = {
        type: 'inline_tool_activity',
        toolName: first.toolName,
        callId: first.callId,
        contentIndexBefore: first.contentIndexBefore,
        collapsed: true,
        status: running ? 'running' : completed ? 'completed' : cancelled ? 'cancelled' : 'error',
        ...resolveGroupTiming(calls, running)
    };
    return { segment, preview: [...labels].join(', '), count: calls.length, expanded: first.groupCollapsed === undefined ? memberExpanded : !first.groupCollapsed, partlyFailed: !running && completed && failed };
};
