/* SoAI - Inline activity duration count-up motion [frontend/assets/ts/features/chat/message/messageview/inlineActivityDurationMotion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { easeOutCubic } from '@core/animations/chartMotion.ts';
import { parseMaxCssDurationMs } from '@core/animations/parseMaxCssDurationMs.ts';
import { syncTextContent } from '@core/dom/patching.ts';
import { getComputedStyleStrict, getPerformance, getRequestAnimationFrame } from '@core/environment/public.ts';
import { serverEpochMs } from '@core/time/clock.ts';
import { formatInlineActivityDurationLabel, INLINE_ACTIVITY_DURATION_COUNTING_ATTRIBUTE, quantizeDurationMsToRefreshInterval } from '@features/chat/message/messageview/inlineActivityDuration.ts';
import { resolveStartedAtMs, syncRunningInlineActivityDuration } from '@features/chat/message/messageview/inlineActivityDurationDomSync.ts';
import { resolveHeaderChildren, resolveInlineActivityHeader } from '@features/chat/message/messageview/inlineActivityHeaderChildrenDomOps.ts';
import { canRevealHeader } from '@features/chat/message/messageview/inlineActivityHeaderMotion.ts';

const countUpRunningInlineActivityDuration = (activity: HTMLElement, fromDurationMs: number): void => {
    const header = resolveInlineActivityHeader(activity);
    const duration = header === null ? null : resolveHeaderChildren(header).duration;
    const startedAtMs = resolveStartedAtMs(activity);
    if (header === null || duration === null || startedAtMs === null || !canRevealHeader(header)) return;
    const countDurationMs = parseMaxCssDurationMs(getComputedStyleStrict(activity).getPropertyValue('--duration-activity-morph'));
    if (countDurationMs <= 0) return;
    const countStartedAt = getPerformance().now();
    const update = (timestamp: number): void => {
        if (!duration.isConnected || !duration.hasAttribute(INLINE_ACTIVITY_DURATION_COUNTING_ATTRIBUTE)) return;
        const progress = (timestamp - countStartedAt) / countDurationMs;
        const nowMs = serverEpochMs();
        const tickerDurationMs = quantizeDurationMsToRefreshInterval(nowMs - startedAtMs, 'floor');
        if (progress >= 1 && tickerDurationMs >= fromDurationMs) {
            duration.removeAttribute(INLINE_ACTIVITY_DURATION_COUNTING_ATTRIBUTE);
            syncRunningInlineActivityDuration(activity, nowMs);
            return;
        }
        syncTextContent(duration, formatInlineActivityDurationLabel(fromDurationMs + Math.max(0, tickerDurationMs - fromDurationMs) * easeOutCubic(Math.min(progress, 1))));
        getRequestAnimationFrame()(update);
    };
    duration.setAttribute(INLINE_ACTIVITY_DURATION_COUNTING_ATTRIBUTE, '');
    syncTextContent(duration, formatInlineActivityDurationLabel(fromDurationMs));
    getRequestAnimationFrame()(update);
};

export { countUpRunningInlineActivityDuration };
