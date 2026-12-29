/* SoAI - Wait activity timing and labels [frontend/assets/ts/features/chat/toolactivity/waitPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { formatDateTimeWithOptions } from '@core/primitives/dateTime.ts';
import { formatCompactDurationFromMs } from '@core/primitives/duration.ts';
import { tryParseJsonText } from '@core/serialization/json.ts';
import { isEpochMsValue } from '@core/time/epochMs.ts';
import { isSameDay } from '@core/time/localCalendar.ts';
import { isJsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { isString } from '@core/typeGuards.ts';
import type { InlineToolActivitySegment } from '@features/chat/message/messageSegments.ts';
import { tryExtractWaitArguments } from '@features/chat/toolactivity/payloadReaders.ts';

const WAIT_ACTIVITY_ATTRIBUTE = 'data-wait-activity';
const SECOND_MS = 1000;
const MINUTE_MS = 60 * SECOND_MS;
const LONG_WAIT_MS = 10 * MINUTE_MS;

type WaitSchedule = { type: 'duration' | 'until'; startedAtMs: number; endsAtMs: number };
type WaitActivity = { callId: string; startedAtMs: number | null; schedule: WaitSchedule | null; reason: string; recovering: boolean };

const resolveWaitSchedule = (type: JsonValue | undefined, started: JsonValue | undefined, ends: JsonValue | undefined): WaitSchedule | null => {
    if ((type !== 'duration' && type !== 'until') || !isEpochMsValue(started) || !isEpochMsValue(ends) || ends <= started) return null;
    return { type, startedAtMs: started, endsAtMs: ends };
};

const resolveWaitActivity = (segment: InlineToolActivitySegment): WaitActivity | null => {
    if (segment.toolName !== 'wait' || segment.status !== 'running') return null;
    const result = isJsonObject(segment.result) ? segment.result['wait_schedule'] : null;
    const schedule = isJsonObject(result) ? resolveWaitSchedule(result['type'], result['started_at_ms'], result['ends_at_ms']) : null;
    return {
        callId: segment.callId,
        startedAtMs: schedule?.startedAtMs ?? (isEpochMsValue(segment.startedAtMs) ? segment.startedAtMs : null),
        schedule,
        reason: tryExtractWaitArguments(segment.inputArguments).reason ?? '',
        recovering: segment.waitTimingRecovering === true
    };
};

const readWaitActivity = (element: Element): WaitActivity | null => {
    const raw = element.getAttribute(WAIT_ACTIVITY_ATTRIBUTE);
    const record = raw ? tryParseJsonText(raw) : null;
    if (!isJsonObject(record) || !isString(record['callId'])) return null;
    const data = record['schedule'];
    const schedule = isJsonObject(data) ? resolveWaitSchedule(data['type'], data['startedAtMs'], data['endsAtMs']) : null;
    return {
        callId: record['callId'],
        startedAtMs: schedule?.startedAtMs ?? (isEpochMsValue(record['startedAtMs']) ? record['startedAtMs'] : null),
        schedule,
        reason: isString(record['reason']) ? record['reason'] : '',
        recovering: record['recovering'] === true
    };
};

const formatWaitTarget = (targetMs: number, nowMs: number): string => {
    const target = new Date(targetMs);
    const timeOptions: Intl.DateTimeFormatOptions = { hour: '2-digit', minute: '2-digit' };
    return formatDateTimeWithOptions(target, isSameDay(target, new Date(nowMs)) ? timeOptions : { ...timeOptions, month: 'short', day: 'numeric', year: 'numeric' });
};

const resolveWaitTiming = (activity: WaitActivity, nowMs: number): { elapsedMs: number | null; totalMs: number | null } => {
    if (activity.startedAtMs === null) return { elapsedMs: null, totalMs: null };
    const elapsedMs = Math.max(0, nowMs - activity.startedAtMs);
    const totalMs = activity.schedule === null ? null : activity.schedule.endsAtMs - activity.schedule.startedAtMs;
    return { elapsedMs: totalMs === null ? elapsedMs : Math.min(elapsedMs, totalMs), totalMs };
};

const formatElapsed = (elapsedMs: number): string => formatCompactDurationFromMs(Math.floor(elapsedMs / SECOND_MS) * SECOND_MS);

const resolveWaitFooter = (activity: WaitActivity, nowMs: number): { text: string; delay: number | null } => {
    if (activity.recovering) return { text: i18n.t('chat.toolActivity.wait.recovering'), delay: null };
    const { elapsedMs, totalMs } = resolveWaitTiming(activity, nowMs);
    if (activity.schedule !== null && elapsedMs !== null && totalMs !== null) {
        const remaining = totalMs - elapsedMs;
        if (remaining === 0) return { text: i18n.t('chat.toolActivity.wait.finishing'), delay: null };
        const longScheduled = activity.schedule.type === 'until' && totalMs >= LONG_WAIT_MS;
        const precision = longScheduled && remaining > MINUTE_MS ? MINUTE_MS : SECOND_MS;
        const left = formatCompactDurationFromMs(Math.ceil(remaining / precision) * precision);
        const text = longScheduled ? i18n.t('chat.toolActivity.wait.scheduled', { remaining: left, time: formatWaitTarget(activity.schedule.endsAtMs, nowMs) }) : i18n.t('chat.toolActivity.wait.remaining', { remaining: left });
        return { text, delay: Math.min(remaining, remaining % precision || precision) };
    }
    const text = elapsedMs === null ? i18n.t('chat.stream.preview.tools.wait.1') : i18n.t('chat.toolActivity.wait.elapsed', { elapsed: formatElapsed(elapsedMs) });
    return { text: [text, activity.reason].filter(Boolean).join(' · '), delay: elapsedMs === null ? null : SECOND_MS - (elapsedMs % SECOND_MS) };
};

const resolveWaitRowTiming = (activity: WaitActivity, nowMs: number): { text: string | null; delay: number | null } => {
    if (activity.recovering) return { text: null, delay: null };
    const { elapsedMs, totalMs } = resolveWaitTiming(activity, nowMs);
    if (elapsedMs === null) return { text: null, delay: null };
    const elapsed = formatElapsed(elapsedMs);
    const delay = SECOND_MS - (elapsedMs % SECOND_MS);
    if (totalMs === null) return { text: elapsed, delay };
    const total = formatCompactDurationFromMs(Math.ceil(totalMs / SECOND_MS) * SECOND_MS);
    const settled = elapsedMs >= totalMs;
    return { text: i18n.t('chat.toolActivity.wait.progress', { elapsed: settled ? total : elapsed, total }), delay: settled ? null : Math.min(delay, totalMs - elapsedMs) };
};

const resolveWaitRowPreview = (activity: WaitActivity, nowMs: number): string => {
    const schedule = activity.schedule;
    const target = schedule?.type === 'until' && !activity.recovering ? i18n.t('chat.toolActivity.wait.until', { time: formatWaitTarget(schedule.endsAtMs, nowMs) }) : '';
    return [target, activity.reason].filter(Boolean).join(' · ');
};

const resolveSettledWaitLabel = (segment: InlineToolActivitySegment): string | null => {
    if (segment.toolName !== 'wait') return null;
    if (segment.status === 'cancelled') return i18n.t('chat.toolActivity.wait.cancelled');
    if (segment.status === 'error') return i18n.t('chat.toolActivity.wait.failed');
    return segment.status === 'completed' ? i18n.t('chat.toolActivity.wait.completed') : null;
};

export { WAIT_ACTIVITY_ATTRIBUTE, readWaitActivity, resolveSettledWaitLabel, resolveWaitActivity, resolveWaitFooter, resolveWaitRowPreview, resolveWaitRowTiming };
