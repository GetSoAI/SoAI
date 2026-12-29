/* SoAI - Inline activity details identity helpers [frontend/assets/ts/features/chat/message/inlineActivityDetailsIdentity.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { deepEqual } from '@core/primitives/equality.ts';
import type { ChatMessage } from '@features/chat/ChatTypes.ts';
import { findInlineActivitySegment, type InlineActivityLookupType } from '@features/chat/message/inlineActivitySegmentLookup.ts';
import type { InlineToolActivitySegment } from '@features/chat/message/messageSegments.ts';
import { resolveInlineActivityDetailsSignature } from '@features/chat/message/messageSegmentSignatures.ts';
import { resolveMessageContentSegmentsForRendering } from '@features/chat/message/messageSegmentsResolution.ts';

const INLINE_ACTIVITY_DETAILS_SIGNATURE_ATTRIBUTE = 'data-details-signature';
const INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE = 'data-details-open-requested';

type InlineActivityDetailsRenderRequest = {
    item: HTMLElement;
    callId: string;
    message: ChatMessage;
    expectedType: InlineActivityLookupType;
    identity: InlineActivityDetailsIdentity;
    signature: string;
};

type InlineActivityDetailsIdentity = {
    conversationId: string | null;
    messageDomId: string;
    expectedType: InlineActivityLookupType;
    callId: string;
    timelineSequenceIndex: number | null;
};

type InlineActivityDetailsCancelRequest = {
    conversationId: string;
    messageDomId: string;
    expectedType: InlineActivityLookupType;
    callId: string;
    timelineSequenceIndex: number | null;
    deferShellOutputRelease?: (release: () => void) => void;
};

type InlineActivityDetailsSignatureCheckRequest = {
    item: HTMLElement;
    message: ChatMessage;
    expectedType: InlineActivityLookupType;
    callId: string;
    timelineSequenceIndex: number | null;
    signature: string;
};

const resolveDirectInlineActivityDetailsRoot = (activityRoot: HTMLElement): HTMLElement | null => {
    for (const child of Array.from(activityRoot.children)) {
        if (child instanceof HTMLElement && child.classList.contains('inline-activity-details')) {
            return child;
        }
    }
    return null;
};

const buildInlineActivityDetailsIdentityKey = (identity: InlineActivityDetailsIdentity): string => {
    const conversationPart = identity.conversationId ?? '';
    const timelineSequenceIndex = identity.timelineSequenceIndex === null ? '' : String(identity.timelineSequenceIndex);
    return [conversationPart.trim(), identity.messageDomId.trim(), identity.expectedType, identity.callId.trim(), timelineSequenceIndex].join(':');
};

const buildInlineActivityDetailsRequestKey = (inputArguments: InlineActivityDetailsCancelRequest): string => {
    return buildInlineActivityDetailsIdentityKey(inputArguments);
};

type InlineActivityDetailsSource = Pick<InlineActivityDetailsIdentity, 'expectedType' | 'callId' | 'timelineSequenceIndex'> & { nowMs: number };

const resolveInlineActivityDetailsSegment = (message: ChatMessage, source: InlineActivityDetailsSource) => {
    const segments = resolveMessageContentSegmentsForRendering(message, {
        cancelledPlaceholderText: i18n.t('chat.notifications.requestCancelled'),
        nowMs: source.nowMs
    });
    return findInlineActivitySegment(segments, source.expectedType, source.callId.trim(), source.timelineSequenceIndex);
};

const resolveInlineActivityDetailsSignatureFromMessage = (inputArguments: InlineActivityDetailsSource & { message: ChatMessage }): string | null => {
    const segment = resolveInlineActivityDetailsSegment(inputArguments.message, inputArguments);
    return segment === null ? null : resolveInlineActivityDetailsSignature({ ...segment, collapsed: false }, inputArguments.nowMs);
};

const withoutGroupState = (segment: InlineToolActivitySegment): InlineToolActivitySegment => {
    const details = { ...segment };
    delete details.followedAtMs;
    delete details.groupCollapsed;
    return details;
};

const inlineToolDetailsSourceIsUnchanged = (rendered: ChatMessage, current: ChatMessage, source: InlineActivityDetailsSource): boolean => {
    const renderedSegment = resolveInlineActivityDetailsSegment(rendered, source);
    const currentSegment = resolveInlineActivityDetailsSegment(current, source);
    return renderedSegment?.type === 'inline_tool_activity' && currentSegment?.type === 'inline_tool_activity' && deepEqual(withoutGroupState(renderedSegment), withoutGroupState(currentSegment), { nullishEqual: false });
};

const isInlineThinkingDetailsProgress = (rendered: ChatMessage, current: ChatMessage, source: InlineActivityDetailsSource): boolean => {
    const previousSegment = resolveInlineActivityDetailsSegment(rendered, source);
    const currentSegment = resolveInlineActivityDetailsSegment(current, source);
    if (previousSegment?.type !== 'inline_thinking_activity' || currentSegment?.type !== 'inline_thinking_activity') return false;
    const bothRunning = previousSegment.status === 'running' && currentSegment.status === 'running';
    const sameAnchor = previousSegment.startedAtMs === currentSegment.startedAtMs && previousSegment.contentIndexBefore === currentSegment.contentIndexBefore;
    return bothRunning && sameAnchor && currentSegment.text.startsWith(previousSegment.text);
};

export { INLINE_ACTIVITY_DETAILS_SIGNATURE_ATTRIBUTE, INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE, buildInlineActivityDetailsIdentityKey, buildInlineActivityDetailsRequestKey, inlineToolDetailsSourceIsUnchanged, isInlineThinkingDetailsProgress, resolveDirectInlineActivityDetailsRoot, resolveInlineActivityDetailsSignatureFromMessage };
export type { InlineActivityDetailsCancelRequest, InlineActivityDetailsIdentity, InlineActivityDetailsRenderRequest, InlineActivityDetailsSignatureCheckRequest, InlineActivityLookupType };
