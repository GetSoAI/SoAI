/* SoAI - Inline status activity identity helpers [frontend/assets/ts/features/chat/message/inlineStatusActivityIdentity.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrimmedString } from '@core/normalize.ts';
import type { InlineLoadingActivitySegment, InlineProcessingActivitySegment, InlineWaitForUserActivitySegment, MessageSegment } from '@features/chat/message/messageSegments.ts';

type InlineStatusActivitySegment = InlineLoadingActivitySegment | InlineProcessingActivitySegment | InlineWaitForUserActivitySegment;
type InlineStatusActivitySegmentType = InlineStatusActivitySegment['type'];

const INLINE_STATUS_ACTIVITY_LIFECYCLE_KEY_ATTRIBUTE = 'data-activity-lifecycle-key';

const isInlineStatusActivitySegment = (segment: MessageSegment): segment is InlineStatusActivitySegment => {
    return segment.type === 'inline_loading_activity' || segment.type === 'inline_processing_activity' || segment.type === 'inline_wait_for_user_activity';
};

const resolveInlineStatusActivitySegmentBaseKey = (segment: InlineStatusActivitySegment, index: number): string => {
    const lifecycleKey = toTrimmedString(segment.activityLifecycleKey);
    if (lifecycleKey) {
        return `${segment.type}:${lifecycleKey}`;
    }
    return `${segment.type}:${String(segment.startedAtMs || index)}`;
};

const renderInlineStatusActivityLifecycleKeyAttribute = (escapeAttribute: (value: string) => string, segment: InlineStatusActivitySegment): string => {
    const lifecycleKey = toTrimmedString(segment.activityLifecycleKey);
    return lifecycleKey ? ` ${INLINE_STATUS_ACTIVITY_LIFECYCLE_KEY_ATTRIBUTE}="${escapeAttribute(lifecycleKey)}"` : '';
};

export { INLINE_STATUS_ACTIVITY_LIFECYCLE_KEY_ATTRIBUTE, isInlineStatusActivitySegment, renderInlineStatusActivityLifecycleKeyAttribute, resolveInlineStatusActivitySegmentBaseKey };
export type { InlineStatusActivitySegment, InlineStatusActivitySegmentType };
