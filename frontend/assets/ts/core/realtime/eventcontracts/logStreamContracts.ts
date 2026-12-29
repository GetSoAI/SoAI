/* SoAI - Scoped log stream policy and complete batch decoding [frontend/assets/ts/core/realtime/eventcontracts/logStreamContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getLogValidation } from '@core/logvalidation/public.ts';
import { normalizeLogLevel, meetsMinimumLogLevel, type LogLevel } from '@core/logvalidation/severity.ts';
import type { LogEntry } from '@core/logvalidation/types.ts';
import { readInteger, readRequiredTrimmedStringValue } from '@core/types/payloadValueReaders.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';

interface LogStreamPolicy {
    handlerId: string;
    backendLevel: LogLevel;
    effectiveMinimum: LogLevel;
    historyCapacity: number;
    historyLimit: number;
    watermark: number;
}

const readLogStreamPolicy = (record: JsonObject): LogStreamPolicy => {
    const backendLevel = normalizeLogLevel(readRequiredTrimmedStringValue(record['backend_level'], 'log.backend_level'));
    const effectiveMinimum = normalizeLogLevel(readRequiredTrimmedStringValue(record['effective_minimum'], 'log.effective_minimum'));
    const handlerId = readRequiredTrimmedStringValue(record['handler_id'], 'log.handler_id');
    const watermark = readInteger(record, 'watermark');
    const historyCapacity = readInteger(record, 'history_capacity');
    const historyLimit = readInteger(record, 'history_limit');
    if (backendLevel === null || effectiveMinimum === null || !meetsMinimumLogLevel(effectiveMinimum, backendLevel)) throw new Error('Invalid log severity policy');
    if (watermark === null || !Number.isSafeInteger(watermark) || watermark < 0) throw new Error('Invalid log watermark');
    if (historyCapacity === null || historyCapacity < 1 || historyCapacity > 10000 || historyLimit === null || historyLimit < 1 || historyLimit > historyCapacity) throw new Error('Invalid log history capacity');
    return { backendLevel, effectiveMinimum, handlerId, watermark, historyCapacity, historyLimit };
};

const decodeScopedLogEntries = (record: JsonObject, policy: LogStreamPolicy): LogEntry[] => {
    if (record['handler_id'] !== policy.handlerId || record['watermark'] !== policy.watermark) throw new Error('Log batch belongs to another history boundary');
    const mode = record['mode'];
    if (mode !== 'history' && mode !== 'live') throw new Error('Invalid log batch mode');
    const entries = record['entries'];
    if (!Array.isArray(entries)) throw new Error('Log batch requires entries');
    let previousSequence = 0;
    return entries.map((value) => {
        const raw = requireRecord(value, 'log entry');
        const validation = getLogValidation().validateLogEntry({ ...raw, handlerId: policy.handlerId });
        const entry = validation.entry;
        if (!validation.valid || entry === null || entry.sequence === undefined) throw new Error('Invalid scoped log entry');
        if (entry.sequence < previousSequence || (mode === 'history' ? entry.sequence > policy.watermark : entry.sequence <= policy.watermark)) throw new Error('Invalid log sequence boundary');
        if (!meetsMinimumLogLevel(entry.level, policy.effectiveMinimum)) throw new Error('Log batch violates the minimum severity');
        previousSequence = entry.sequence;
        return entry;
    });
};

export { readLogStreamPolicy, decodeScopedLogEntries };
export type { LogStreamPolicy };
