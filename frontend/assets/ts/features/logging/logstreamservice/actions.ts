/* SoAI - Logging feature log stream service actions [frontend/assets/ts/features/logging/logstreamservice/actions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { coerceErrorMessage, ensureError } from '@core/errors/coerce.ts';
import type { TelemetryFields, TelemetryValue } from '@core/telemetry/contracts.ts';
import type { LogDataValidator } from '@core/logvalidation/public.ts';
import type { LogEntry } from '@core/logNormalization.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { isArray, isFunction, isNullOrUndefined } from '@core/typeGuards.ts';
import { DEFAULT_REPLAY_LIMIT, MAX_BUFFER_SIZE } from '@features/logging/logstreamservice/constants.ts';
import type { LogEvent, LogStreamEvent, LogStreamListener, LogSubscriber, SnapshotMeta, SnapshotPayload } from '@features/logging/logstreamservice/types.ts';

interface LogStreamSubscriberState {
    subscribers: Map<LogStreamListener, LogSubscriber>;
    replayedSubscribers: Set<LogStreamListener>;
    logBuffer: LogEntry[];
    snapshotMeta: SnapshotMeta;
    currentBufferSize: number;
    fulfilledHistoryLimit: number;
}

interface LogStreamLogger {
    logError: (message: string, detail?: TelemetryValue) => void;
    logWarn: (message: string, detail?: TelemetryValue) => void;
    logDebug: (message: string, detail?: TelemetryValue) => void;
}

const cloneLogEntry = (entry: LogEntry): LogEntry => {
    return Object.freeze({ ...entry });
};

const cloneLogStreamEvent = (event: LogStreamEvent, source: string): LogStreamEvent => {
    if (event.type === 'log') {
        return { ...event, source, entry: { ...event.entry } };
    }
    if (event.type === 'history') {
        return { ...event, source, entries: event.entries.map((entry) => ({ ...entry })) };
    }
    return { ...event, source };
};

const updateBufferFromResolved = (state: LogStreamSubscriberState, resolved: SnapshotPayload): void => {
    state.logBuffer = resolved.entries.slice(-MAX_BUFFER_SIZE).map(cloneLogEntry);
    const size = Math.min(resolved.entries.length, MAX_BUFFER_SIZE);
    if (size > state.currentBufferSize) {
        state.currentBufferSize = size;
    }
    state.snapshotMeta = { source: resolved.source, limit: resolved.limit, receivedAt: resolved.receivedAt };
};

const safeNotifySubscriber = (callback: LogStreamListener, event: LogStreamEvent, logger: LogStreamLogger, publishMetric: (metric: string, value: number, tags: TelemetryFields) => void, source: string): void => {
    try {
        callback(event);
    } catch (error) {
        const runtimeError = ensureError(error);
        logger.logWarn('Subscriber callback threw error', runtimeError);
        publishMetric('logs.stream.subscriberError', 1, { eventType: event.type, source });
    }
};

const notifySubscribers = (state: LogStreamSubscriberState, event: LogStreamEvent, logger: LogStreamLogger, publishMetric: (metric: string, value: number, tags: TelemetryFields) => void): void => {
    state.subscribers.forEach((subscriber, callback) => {
        if (event.type === 'history' && state.fulfilledHistoryLimit < subscriber.replayLimit) return;
        const source = event.source ?? state.snapshotMeta.source;
        const payload = cloneLogStreamEvent(event, source);
        safeNotifySubscriber(callback, payload, logger, publishMetric, state.snapshotMeta.source);
    });
};

const notifySubscribersBatch = (state: LogStreamSubscriberState, events: LogStreamEvent[], logger: LogStreamLogger, publishMetric: (metric: string, value: number, tags: TelemetryFields) => void): void => {
    if (!isArray(events) || events.length === 0) {
        return;
    }
    state.subscribers.forEach((_unusedValue, callback) => {
        events.forEach((event) => {
            const source = event.source ?? state.snapshotMeta.source;
            const payload = cloneLogStreamEvent(event, source);
            safeNotifySubscriber(callback, payload, logger, publishMetric, state.snapshotMeta.source);
        });
    });
};

const validateReplayLimit = (validator: LogDataValidator, limit: number | undefined, logger: Pick<LogStreamLogger, 'logError'>): number => {
    if (isNullOrUndefined(limit)) {
        return DEFAULT_REPLAY_LIMIT;
    }
    const result = validator.validateReplayLimit(limit);
    if (!result.valid) {
        const message = coerceErrorMessage(result.error, 'Unknown validation error');
        logger.logError(`Invalid replay limit: ${message}`, result.error === undefined ? undefined : ensureError(result.error));
        return DEFAULT_REPLAY_LIMIT;
    }
    return result.limit;
};

const replayBufferToSubscriber = (state: Pick<LogStreamSubscriberState, 'logBuffer' | 'snapshotMeta'>, callback: LogStreamListener, limit: number): void => {
    if (!isFunction(callback)) {
        throw new Error('Replay callback must be a function');
    }
    const validatedLimit = clampNumber(limit, 1, MAX_BUFFER_SIZE);
    const start = Math.max(0, state.logBuffer.length - validatedLimit);
    const slice = state.logBuffer.slice(start);
    callback({ type: 'history', entries: slice.map((entry) => ({ ...entry })), source: state.snapshotMeta.source, limit: validatedLimit });
    callback({
        type: 'snapshot',
        status: 'replay-complete',
        total: slice.length,
        limit: validatedLimit,
        source: state.snapshotMeta.source
    });
};

const trimLogBuffers = (state: Pick<LogStreamSubscriberState, 'logBuffer' | 'currentBufferSize'>): void => {
    if (state.logBuffer.length > state.currentBufferSize) {
        const excess = state.logBuffer.length - state.currentBufferSize;
        state.logBuffer.splice(0, excess);
    }
};

const addEntriesToBuffer = (state: Pick<LogStreamSubscriberState, 'logBuffer' | 'currentBufferSize'>, entries: readonly (LogEntry | null | undefined)[], validator: LogDataValidator, logger: Pick<LogStreamLogger, 'logError'>, scheduleBufferSync: () => void): void => {
    let bufferChanged = false;
    const identities = new Set(state.logBuffer.flatMap((entry) => (entry.recordId ? [entry.recordId] : [])));
    try {
        for (const entry of entries) {
            if (!entry) {
                if (bufferChanged) trimLogBuffers(state);
                logger.logError('Cannot add null or undefined to buffer');
                continue;
            }
            const validation = validator.validateLogEntry(entry);
            if (!validation.valid) {
                if (bufferChanged) trimLogBuffers(state);
                logger.logError(`Invalid log entry: ${validation.errors.join(', ')}`);
                continue;
            }
            if (entry.recordId && identities.has(entry.recordId)) continue;
            if (entry.recordId) identities.add(entry.recordId);
            state.logBuffer.push(cloneLogEntry(entry));
            const compactionThreshold = Math.min(MAX_BUFFER_SIZE, Math.max(1, state.currentBufferSize * 2));
            if (!bufferChanged || state.logBuffer.length >= compactionThreshold) {
                trimLogBuffers(state);
                bufferChanged = true;
            }
            scheduleBufferSync();
        }
    } finally {
        if (bufferChanged) trimLogBuffers(state);
    }
};

const updateCurrentBufferSize = (state: Pick<LogStreamSubscriberState, 'subscribers' | 'currentBufferSize' | 'logBuffer' | 'fulfilledHistoryLimit'>): void => {
    if (state.subscribers.size === 0) return;
    const maximum = Math.max(...Array.from(state.subscribers.values(), (subscriber) => subscriber.replayLimit));
    state.currentBufferSize = Math.min(maximum, MAX_BUFFER_SIZE);
    state.fulfilledHistoryLimit = Math.min(state.fulfilledHistoryLimit, state.currentBufferSize);
    trimLogBuffers(state);
};

const toLogEvent = (entry: LogEntry, source: string, mode: string | null): LogEvent => {
    const event: LogEvent = { type: 'log', entry, source };
    if (mode === 'history' || mode === 'replay') {
        event.mode = mode;
    }
    return event;
};

export { addEntriesToBuffer, cloneLogEntry, notifySubscribers, notifySubscribersBatch, replayBufferToSubscriber, toLogEvent, updateBufferFromResolved, updateCurrentBufferSize, validateReplayLimit };
export type { LogStreamLogger, LogStreamSubscriberState };
