/* SoAI - Logging feature stream update handlers [frontend/assets/ts/features/logging/logstreamservice/streamUpdateHandlers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import type { TelemetryFields } from '@core/telemetry/contracts.ts';
import type { LogNormalizer } from '@core/logNormalization.ts';
import type { LogDataValidator } from '@core/logvalidation/public.ts';
import type { JsonValue, JsonObject } from '@core/types/jsonValues.ts';
import { getTypeOf, isArray, isObject } from '@core/typeGuards.ts';
import { addEntriesToBuffer, notifySubscribers, notifySubscribersBatch, toLogEvent, updateBufferFromResolved, type LogStreamLogger } from '@features/logging/logstreamservice/actions.ts';
import type { LogStreamMutableState } from '@features/logging/logstreamservice/state.ts';
import { LogStreamError } from '@core/realtime/streammanager/transport/logStreamError.ts';
import { cleanStr } from '@features/logging/logstreamservice/constants.ts';
import { isHistoryReplayMode } from '@features/logging/logstreamservice/mappers.ts';
import type { LogStreamEvent } from '@features/logging/logstreamservice/types.ts';

interface StreamUpdateContext {
    state: LogStreamMutableState;
    normalizer: LogNormalizer;
    validator: LogDataValidator;
    logger: LogStreamLogger;
    publishMetric: (metric: string, value: number, tags: TelemetryFields) => void;
    syncSharedBuffer: () => void;
}

const handleLogBatch = (context: StreamUpdateContext, entries: JsonValue | null | undefined[], source: JsonValue | null | undefined, mode: JsonValue | null | undefined, batch?: JsonObject | null): void => {
    if (!isArray(entries)) {
        context.logger.logError(`Batch entries must be array, got ${getTypeOf(entries)}`);
        return;
    }
    const resolvedSource = cleanStr(source) || context.state.snapshotMeta.source;
    if (resolvedSource !== context.state.snapshotMeta.source) {
        context.logger.logWarn('Received log batch for inactive source', {
            active: context.state.snapshotMeta.source,
            received: resolvedSource
        });
        return;
    }
    const normalizedMode = cleanStr(mode)?.toLowerCase() ?? null;
    const eventMode: 'live' | 'history' | 'replay' = isHistoryReplayMode(normalizedMode) ? normalizedMode : 'live';

    context.publishMetric('logs.stream.batchSize', entries.length, {
        source: resolvedSource,
        mode: eventMode
    });

    const normalizedEntries = entries.map((entry) => context.normalizer.normalizeLogEntry(entry));
    const identities = new Set<string>();
    const uniqueEntries = normalizedEntries.filter((entry) => {
        if (!entry.recordId) return true;
        if (identities.has(entry.recordId)) return false;
        identities.add(entry.recordId);
        return true;
    });
    if (eventMode === 'history') {
        const handlerId = batch?.['handler_id'];
        const watermark = batch?.['watermark'];
        if (context.state.snapshotMeta.source === 'core') {
            if (typeof handlerId !== 'string' || typeof watermark !== 'number' || context.state.policy?.handlerId !== handlerId) throw new LogStreamError('Invalid authoritative history boundary', 'retry');
            const newer = context.state.logBuffer.filter((entry) => entry.handlerId === handlerId && entry.sequence !== undefined && entry.sequence > watermark);
            for (const entry of newer) {
                if (entry.recordId && !identities.has(entry.recordId)) uniqueEntries.push(entry);
            }
        }
        context.state.fulfilledHistoryLimit = context.state.connectionHistoryLimit;
        context.state.historyCurrent = true;
        updateBufferFromResolved(context.state, {
            entries: uniqueEntries,
            source: resolvedSource,
            limit: context.state.currentBufferSize,
            receivedAt: Date.now()
        });
        context.syncSharedBuffer();
        notifySubscribers(
            context.state,
            {
                type: 'history',
                entries: context.state.logBuffer.slice(-context.state.currentBufferSize),
                source: resolvedSource,
                limit: context.state.currentBufferSize
            },
            context.logger,
            context.publishMetric
        );
        return;
    }

    const retainedIdentities = new Set(context.state.logBuffer.flatMap((entry) => (entry.recordId ? [entry.recordId] : [])));
    const freshEntries = uniqueEntries.filter((entry) => {
        if (context.state.policy && entry.sequence !== undefined && entry.sequence <= context.state.lastReceivedSequence) return false;
        return !entry.recordId || !retainedIdentities.has(entry.recordId);
    });
    const lastEntry = freshEntries[freshEntries.length - 1];
    if (lastEntry?.sequence !== undefined) context.state.lastReceivedSequence = lastEntry.sequence;
    addEntriesToBuffer(context.state, freshEntries, context.validator, context.logger, context.syncSharedBuffer);
    const batchEvents: LogStreamEvent[] = freshEntries.map((normalized) => toLogEvent(normalized, resolvedSource, eventMode));
    if (batchEvents.length > 0) {
        notifySubscribersBatch(context.state, batchEvents, context.logger, context.publishMetric);
    }
};

const handleSingleLogLine = (context: StreamUpdateContext, payload: JsonValue | null | undefined): void => {
    if (!payload || !isObject(payload)) {
        context.logger.logError('log_line payload missing entry field');
        return;
    }
    const entryValue = payload['entry'] !== undefined ? payload['entry'] : payload;
    const source = cleanStr(payload['source']) || context.state.snapshotMeta.source;
    const mode = cleanStr(payload['mode']);
    if (source !== context.state.snapshotMeta.source) {
        context.logger.logWarn('Received log line for inactive source', {
            active: context.state.snapshotMeta.source,
            received: source
        });
        return;
    }

    try {
        const entry = context.normalizer.normalizeLogEntry(entryValue);
        addEntriesToBuffer(context.state, [entry], context.validator, context.logger, context.syncSharedBuffer);
        context.publishMetric('logs.stream.singleEntry', 1, {
            source,
            mode: mode ? mode.toLowerCase() : 'live'
        });
        notifySubscribers(context.state, toLogEvent(entry, source, mode?.toLowerCase() ?? null), context.logger, context.publishMetric);
    } catch (error) {
        const runtimeError = ensureError(error);
        context.logger.logWarn('Single log entry invalid, skipping', runtimeError);
        context.publishMetric('logs.stream.invalidEntry', 1, { source });
    }
};

export { handleLogBatch, handleSingleLogLine };
export type { StreamUpdateContext };
