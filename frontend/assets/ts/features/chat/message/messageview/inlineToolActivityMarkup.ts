/* SoAI - Chat feature inline tool activity markup [frontend/assets/ts/features/chat/message/messageview/inlineToolActivityMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { canStopShellActivity } from '@features/chat/message/messageview/subagentToolCallSegments.ts';
import { i18n } from '@core/i18n/index.ts';
import { isEpochMsNumber } from '@core/time/epochMs.ts';
import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { renderInlineStatusIcon } from '@features/chat/message/messageview/inlineActivityStatusRendering.ts';
import { resolveInlineActivityName } from '@features/chat/message/messageview/inlineActivityName.ts';
import { resolveInlineToolHeaderPreview } from '@features/chat/message/messageview/inlineToolActivityPayloadParsing.ts';
import { isInlineToolActivityExplicitlyNonExpandable, type InlineToolActivityPresentation } from '@features/chat/message/messageview/inlineToolActivityPresentation.ts';
import { renderInlineActivityChrome } from '@features/chat/message/messageview/inlineActivityChrome.ts';
import { renderInlineActivityHeaderRow, renderInlineActivityIcon, renderInlineActivityLeadingIcon, renderInlineActivityPreview, renderInlineActivityStreamedPreview, type InlineActivityStopButtonArguments } from '@features/chat/message/messageview/inlineActivityHeaderRow.ts';
import { resolveSubagentLatestActivityName } from '@features/chat/message/messageview/subagentStreamSegments.ts';
import type { ActivityGroupSummary, ChatMessageRenderHost, InlineToolActivitySegment } from '@features/chat/message/messageview/types.ts';
import { INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE, INLINE_ACTIVITY_DETAILS_SIGNATURE_ATTRIBUTE } from '@features/chat/message/inlineActivityDetailsIdentity.ts';
import { CONTEXT_COMPACTION_TOOL_LEAF } from '@features/chat/message/contextcompaction/detection.ts';
import { resolveAssistantVariantIdentity } from '@core/chat/assistantIdentity.ts';
import { WAIT_ACTIVITY_ATTRIBUTE, resolveSettledWaitLabel, resolveWaitActivity, resolveWaitRowPreview, resolveWaitRowTiming } from '@features/chat/toolactivity/waitPresentation.ts';

const SUBAGENT_ACTIVITY_PREVIEW_DELAY_MS = 15_000;

const renderToolIcon = (host: ChatMessageRenderHost, segment: InlineToolActivitySegment, toolLeafName: string): string => {
    if (segment.status === 'error') {
        return renderInlineStatusIcon(host, segment.status, 'plugin');
    }
    if (toolLeafName === 'wait') {
        return renderInlineStatusIcon(host, segment.status, 'clock');
    }
    if (toolLeafName === CONTEXT_COMPACTION_TOOL_LEAF) {
        return renderInlineStatusIcon(host, segment.status, 'agent-compact');
    }
    const toolIconSvg = host.getToolIconHtml(segment.toolName);
    if (toolIconSvg) {
        return renderInlineActivityIcon({ innerHtml: toolIconSvg });
    }
    if (toolLeafName === 'subagent_spawn') {
        return renderInlineStatusIcon(host, segment.status, 'model-default');
    }
    return renderInlineStatusIcon(host, segment.status, 'plugin');
};

const renderSubagentHeaderPreview = (host: ChatMessageRenderHost, segment: InlineToolActivitySegment, toolLeafName: string, previewText: string): string | undefined => {
    const startedAtMs = segment.startedAtMs;
    if (toolLeafName !== 'subagent_spawn' || segment.status !== 'running' || typeof startedAtMs !== 'number' || !isEpochMsNumber(startedAtMs)) {
        return undefined;
    }
    const activityName = resolveSubagentLatestActivityName(segment);
    const latest = activityName ?? previewText;
    if (!latest) {
        return undefined;
    }
    const revealAtMs = startedAtMs + SUBAGENT_ACTIVITY_PREVIEW_DELAY_MS;
    const visible = activityName !== null && host.nowMs() >= revealAtMs ? activityName : previewText;
    return renderInlineActivityStreamedPreview(host, { status: 'running', visible, latest, revealAtMs });
};

const resolveInlineToolStopButton = (segment: InlineToolActivitySegment, toolLeafName: string): InlineActivityStopButtonArguments | null => {
    if (toolLeafName !== 'shell' || !canStopShellActivity(segment)) {
        return null;
    }
    const assistantIdentity = resolveAssistantVariantIdentity({
        assistantTurnTimestamp: segment.assistantTurnAtMs,
        modelVariantIndex: segment.modelVariantIndex
    });
    if (assistantIdentity === null) {
        return null;
    }
    return {
        actionId: CHAT_ACTIONS.STOP_SHELL,
        callId: segment.callId,
        assistantTurnAtMs: assistantIdentity.assistantTurnTimestamp,
        modelVariantIndex: assistantIdentity.modelVariantIndex,
        label: i18n.t('chat.toolActivity.stopShellHeader')
    };
};

const renderInlineToolActivityMarkup = (host: ChatMessageRenderHost, segment: InlineToolActivitySegment, details: { group?: ActivityGroupSummary; presentation: InlineToolActivityPresentation; detailsSignature: string }): string => {
    const isCollapsed = segment.collapsed !== false;
    const settledWaitLabel = resolveSettledWaitLabel(segment);
    const normalizedName = settledWaitLabel ?? resolveInlineActivityName(segment);
    const toolLeafName = details.presentation.toolLeafName;
    const isContextCompaction = toolLeafName === CONTEXT_COMPACTION_TOOL_LEAF;
    const isTerminalContextCompaction = segment.status === 'completed' || segment.status === 'error';
    const isExplicitlyNonExpandable = isInlineToolActivityExplicitlyNonExpandable(toolLeafName);
    const isRunningExpandableTool = segment.status === 'running' && !isExplicitlyNonExpandable;
    const hasExpandableDetails = details.presentation.hasDetails || isRunningExpandableTool;
    const group = details.group;
    const toggleEnabled = Boolean(group) || (segment.status !== 'pending' && hasExpandableDetails && (!isContextCompaction || isTerminalContextCompaction));
    const leadingIconHtml = toggleEnabled ? renderInlineActivityLeadingIcon(host, { variant: 'expander', iconName: 'chevron-right', options: { size: 10, strokeWidth: 4 } }) : renderInlineActivityLeadingIcon(host, { variant: 'hourglass', iconName: 'hourglass', options: { size: 8, strokeWidth: 1.5 } });
    const openRequested = toggleEnabled && !isCollapsed;
    const waitActivity = resolveWaitActivity(segment);
    const nowMs = host.nowMs();
    const headerPreview = group ? { text: group.preview, fileDetail: false } : resolveInlineToolHeaderPreview(segment);
    const previewText = waitActivity === null ? headerPreview.text : resolveWaitRowPreview(waitActivity, nowMs);
    const waitDuration = waitActivity === null || host.getActivityDurationDisplayMode() !== 'all' ? null : resolveWaitRowTiming(waitActivity, nowMs).text;
    const chrome = renderInlineActivityChrome(host, {
        segment,
        mainIconHtml: renderToolIcon(host, segment, toolLeafName),
        previewHtml: headerPreview.fileDetail && previewText ? renderInlineActivityPreview(host, { text: previewText, fileDetail: true }) : renderSubagentHeaderPreview(host, segment, toolLeafName, previewText),
        previewText,
        durationHtml: waitActivity === null ? undefined : waitDuration === null ? '' : `<span class="inline-activity-duration">${host.escapeHtml(waitDuration)}</span>`
    });
    const activityTypeClass = isContextCompaction ? ' inline-activity-context-compaction' : '';
    const activityClasses = `inline-activity inline-activity-type-tool${activityTypeClass} ${chrome.statusClass}`;
    const headerHtml = renderInlineActivityHeaderRow(host, {
        tagName: 'div',
        leadingIconHtml,
        statusLedHtml: chrome.statusDotHtml,
        mainIconHtml: chrome.mainIconHtml,
        name: normalizedName,
        previewHtml: chrome.previewHtml,
        durationHtml: chrome.durationHtml,
        actionId: toggleEnabled ? CHAT_ACTIONS.TOGGLE_TOOL_ACTIVITY_ITEM : undefined,
        callId: group ? undefined : segment.callId,
        requiresCallId: !group,
        toggleEnabled,
        ...(group ? { group } : {}),
        stopButton: group ? undefined : resolveInlineToolStopButton(segment, toolLeafName)
    });
    if (group) {
        const partlyFailedClass = group.partlyFailed ? ' inline-activity-group-partly-failed' : '';
        return `<div class="${activityClasses} inline-activity-group-summary${partlyFailedClass}" data-presence-atomic data-collapsed="true"${chrome.startedAtAttr}${chrome.settledDurationAttr}>${headerHtml}</div>`;
    }
    const detailsSignature = hasExpandableDetails ? details.detailsSignature : '';
    const signatureAttr = hasExpandableDetails ? ` ${INLINE_ACTIVITY_DETAILS_SIGNATURE_ATTRIBUTE}="${host.escapeAttribute(detailsSignature)}"` : '';
    const openRequestedAttr = openRequested ? ` ${INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE}="true"` : '';
    const waitAttribute = waitActivity === null ? '' : ` ${WAIT_ACTIVITY_ATTRIBUTE}="${host.escapeAttribute(JSON.stringify(waitActivity))}"`;
    const settledDurationAttr = settledWaitLabel === null ? chrome.settledDurationAttr : '';
    const startedAtAttr = waitActivity?.startedAtMs == null ? chrome.startedAtAttr : ` data-started-at-ms="${host.escapeAttribute(String(waitActivity.startedAtMs))}"`;
    return `<div class="${activityClasses}" data-tool-leaf="${host.escapeAttribute(toolLeafName)}" data-call-id="${host.escapeAttribute(segment.callId)}"${signatureAttr}${openRequestedAttr} data-collapsed="true"${startedAtAttr}${settledDurationAttr}${waitAttribute}>${headerHtml}</div>`;
};

export { renderInlineToolActivityMarkup };
