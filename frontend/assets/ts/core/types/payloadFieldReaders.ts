/* SoAI - Shared types payload field readers [frontend/assets/ts/core/types/payloadFieldReaders.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { hasOwn } from '@core/typeGuards.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { readRequiredJsonObjectArrayValue } from '@core/types/payloadRecordReaders.ts';
import { readRequiredNonNegativeIntegerValue, readNullableNonNegativeIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { readNullableTrimmedStringValue, readRequiredTrimmedStringValue } from '@core/types/payloadValueReaders.ts';

type IndexedPayloadRecord<TValue> = {
    [key: string]: TValue | undefined;
};

const readRequiredRecordArrayField = <TValue>(record: IndexedPayloadRecord<TValue>, key: string, label: string): JsonObject[] => {
    if (!hasOwn(record, key)) {
        throw new Error(`${label} is required.`);
    }
    return readRequiredJsonObjectArrayValue(record[key], label);
};

const readOptionalRecordArrayField = <TValue>(record: IndexedPayloadRecord<TValue>, key: string, label: string): JsonObject[] => {
    if (!hasOwn(record, key) || record[key] === null || record[key] === undefined) {
        return [];
    }
    return readRequiredJsonObjectArrayValue(record[key], label);
};

const readTrimmedStringField = (record: JsonObject, field: string, label: string): string => readRequiredTrimmedStringValue(record[field], `${label}.${field}`);

const readNullableTrimmedStringField = (record: JsonObject, field: string, label: string): string | null => readNullableTrimmedStringValue(record[field], `${label}.${field}`);

const readRequiredCountField = (record: JsonObject, field: string, label: string): number => readRequiredNonNegativeIntegerValue(record[field], `${label}.${field}`);

const readNullableCountField = (record: JsonObject, field: string, label: string): number | null => readNullableNonNegativeIntegerValue(record[field], `${label}.${field}`);

export { readTrimmedStringField, readNullableTrimmedStringField, readNullableCountField, readRequiredCountField, readOptionalRecordArrayField, readRequiredRecordArrayField };
