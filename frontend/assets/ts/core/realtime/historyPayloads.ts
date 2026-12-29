/* SoAI - Shared realtime history payloads [frontend/assets/ts/core/realtime/historyPayloads.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeOptionalHistoryAvailability, type HistoryAvailability } from '@core/realtime/historyAvailabilityContracts.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import { readNullableFiniteNumberValue, readRequiredFiniteNumberValue } from '@core/types/payloadNumberReaders.ts';
import { readRequiredBooleanValue, readRequiredTrimmedStringValue } from '@core/types/payloadValueReaders.ts';

interface HistoryMetadata {
    aggregation: string;
    intervalMs: number;
    requestedIntervalMs: number | null;
    intervalSource: string;
    startTsMs: number;
    requestedStartTsMs: number;
    endTsMs: number;
    requestedEndTsMs: number;
    alignedStartTsMs: number;
    alignedEndTsMs: number;
    durationMs: number;
    requestedDurationMs: number;
    points: number;
    requestedPoints: number;
    effectivePoints: number;
    maxPoints: number;
    bucketCount: number;
    bucketGapCount: number;
    loggingIntervalMs: number;
    supportsOhlc: boolean;
    retentionApplied: boolean;
    retentionStartTsMs: number | null;
    supportedIntervalsMs: number[];
    availability: HistoryAvailability | null;
}

const decodeHistoryNumberArray = (value: JsonValue | undefined, label: string): number[] => {
    if (!Array.isArray(value)) throw new TypeError(`${label} must be an array`);
    return value.map((entry, index) => readRequiredFiniteNumberValue(entry, `${label}[${String(index)}]`));
};

const decodeHistoryMetadata = (record: JsonObject, source: 'hardware' | 'metrics'): HistoryMetadata => {
    const label = source === 'hardware' ? 'Hardware history.metadata' : 'Metrics history.metadata';
    const requiredNumber = (key: string): number => readRequiredFiniteNumberValue(record[key], `${label}.${key}`);
    const nullableNumber = (key: string): number | null => {
        const value = record[key];
        if (source === 'hardware') return readNullableFiniteNumberValue(value, `${label}.${key}`);
        return value === null ? null : requiredNumber(key);
    };
    const supportedIntervals = record['supported_intervals_ms'];
    return {
        aggregation: readRequiredTrimmedStringValue(record['aggregation'], `${label}.aggregation`),
        intervalMs: requiredNumber('interval_ms'),
        requestedIntervalMs: nullableNumber('requested_interval_ms'),
        intervalSource: readRequiredTrimmedStringValue(record['interval_source'], `${label}.interval_source`),
        startTsMs: requiredNumber('start_ts_ms'),
        requestedStartTsMs: requiredNumber('requested_start_ts_ms'),
        endTsMs: requiredNumber('end_ts_ms'),
        requestedEndTsMs: requiredNumber('requested_end_ts_ms'),
        alignedStartTsMs: requiredNumber('aligned_start_ts_ms'),
        alignedEndTsMs: requiredNumber('aligned_end_ts_ms'),
        durationMs: requiredNumber('duration_ms'),
        requestedDurationMs: requiredNumber('requested_duration_ms'),
        points: requiredNumber('points'),
        requestedPoints: requiredNumber('requested_points'),
        effectivePoints: requiredNumber('effective_points'),
        maxPoints: requiredNumber('max_points'),
        bucketCount: requiredNumber('bucket_count'),
        bucketGapCount: requiredNumber('bucket_gap_count'),
        loggingIntervalMs: requiredNumber('logging_interval_ms'),
        supportsOhlc: readRequiredBooleanValue(record['supports_ohlc'], `${label}.supports_ohlc`),
        retentionApplied: readRequiredBooleanValue(record['retention_applied'], `${label}.retention_applied`),
        retentionStartTsMs: nullableNumber('retention_start_ts_ms'),
        supportedIntervalsMs: source === 'hardware' && (supportedIntervals === undefined || supportedIntervals === null) ? [] : decodeHistoryNumberArray(supportedIntervals, `${label}.supported_intervals_ms`),
        availability: decodeOptionalHistoryAvailability(record, label)
    };
};

interface TimestampValueHistoryPayload {
    timestamps: number[];
    values: number[];
    intervalMs: number;
}

const readTimestampValueHistoryPayload = (response: { timestampsMs: number[]; values: (number | null)[]; intervalMs: number }): TimestampValueHistoryPayload => {
    const timestamps = response.timestampsMs;
    const values = response.values;
    if (timestamps.length !== values.length) throw new TypeError('Metrics history timestamps and values must have matching lengths');
    return {
        timestamps,
        values: values.map((value) => value ?? Number.NaN),
        intervalMs: response.intervalMs
    };
};

export { decodeHistoryMetadata, decodeHistoryNumberArray, readTimestampValueHistoryPayload };
export type { HistoryMetadata, TimestampValueHistoryPayload };
