/* SoAI - Frontend realtime metrics history V1 contracts [frontend/assets/ts/core/realtime/metricsHistoryContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeHistoryMetadata, decodeHistoryNumberArray, type HistoryMetadata } from '@core/realtime/historyPayloads.ts';
import { hasOwn } from '@core/typeGuards.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import { readRequiredFiniteNumberValue } from '@core/types/payloadNumberReaders.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredTrimmedStringValue } from '@core/types/payloadValueReaders.ts';

interface MetricsHistoryMetadata extends HistoryMetadata {
    metricKey: string;
}

interface MetricsHistoryPayload {
    aggregation: string;
    intervalMs: number;
    timestampsMs: number[];
    values: (number | null)[];
    sampleCounts: number[] | null;
    ohlc: (JsonObject | null)[];
    metadata: MetricsHistoryMetadata;
}

const nullableNumberArray = (value: JsonValue | undefined, label: string): (number | null)[] => {
    if (!Array.isArray(value)) throw new TypeError(`${label} must be an array`);
    return value.map((entry, index) => (entry === null ? null : readRequiredFiniteNumberValue(entry, `${label}[${String(index)}]`)));
};

const nullableObjectArray = (value: JsonValue | undefined, label: string): (JsonObject | null)[] => {
    if (!Array.isArray(value)) throw new TypeError(`${label} must be an array`);
    return value.map((entry, index) => (entry === null ? null : requireRecord(entry, `${label}[${String(index)}]`)));
};

const decodeMetricsHistoryMetadata = (value: JsonValue | undefined): MetricsHistoryMetadata => {
    const record = requireRecord(value, 'Metrics history.metadata');
    if (hasOwn(record, 'intervalMs') || hasOwn(record, 'metricKey')) throw new TypeError('Metrics history.metadata must use canonical V1 wire fields');
    return {
        ...decodeHistoryMetadata(record, 'metrics'),
        metricKey: readRequiredTrimmedStringValue(record['metric_key'], 'Metrics history.metadata.metric_key')
    };
};

const decodeMetricsHistoryPayload = (value: JsonValue): MetricsHistoryPayload => {
    const record = requireRecord(value, 'Metrics history');
    if (hasOwn(record, 'timestampsMs') || hasOwn(record, 'intervalMs')) throw new TypeError('Metrics history must use canonical V1 wire fields');
    const timestampsMs = decodeHistoryNumberArray(record['timestamps_ms'], 'Metrics history.timestamps_ms');
    const values = nullableNumberArray(record['values'], 'Metrics history.values');
    const aggregation = readRequiredTrimmedStringValue(record['aggregation'], 'Metrics history.aggregation');
    if (aggregation !== 'ohlc' && aggregation !== 'delta_ohlc' && record['sample_counts'] === undefined) throw new TypeError('Metrics value history.sample_counts is required');
    const sampleCounts = record['sample_counts'] === undefined ? null : decodeHistoryNumberArray(record['sample_counts'], 'Metrics history.sample_counts');
    const ohlc = record['ohlc'] === undefined ? [] : nullableObjectArray(record['ohlc'], 'Metrics history.ohlc');
    if (timestampsMs.length !== values.length || (sampleCounts && sampleCounts.length !== timestampsMs.length) || (ohlc.length > 0 && ohlc.length !== timestampsMs.length)) throw new TypeError('Metrics history arrays must have matching lengths');
    if (sampleCounts && sampleCounts.some((count) => !Number.isSafeInteger(count) || count < 0)) throw new TypeError('Metrics history.sample_counts must contain nonnegative integers');
    return {
        aggregation,
        intervalMs: readRequiredFiniteNumberValue(record['interval_ms'], 'Metrics history.interval_ms'),
        timestampsMs,
        values,
        sampleCounts,
        ohlc,
        metadata: decodeMetricsHistoryMetadata(record['metadata'])
    };
};

export { decodeMetricsHistoryPayload };
export type { MetricsHistoryMetadata, MetricsHistoryPayload };
