/* SoAI - Deeply immutable resource value publication [frontend/assets/ts/core/realtime/streammanager/resources/resourceValue.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { cloneJsonValue } from '@core/primitives/clone.ts';
import { isArray, isObject } from '@core/typeGuards.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';

type ResourceRecordGuard = (value: JsonValue) => value is JsonObject;

const freezeResourceValue = (value: JsonValue, isRecord: ResourceRecordGuard): JsonValue => {
    if (isArray(value)) return Object.freeze(value.map((entry) => freezeResourceValue(entry, isRecord)));
    if (value === null || typeof value !== 'object') return value;
    if (!isRecord(value)) return value;
    const frozenRecord: JsonObject = {};
    for (const [key, entry] of Object.entries(value)) frozenRecord[key] = freezeResourceValue(entry, isRecord);
    return Object.freeze(frozenRecord);
};

const freezeJsonValue = (value: JsonValue): JsonValue => freezeResourceValue(value, isJsonObject);

const immutableResourceValues = new WeakSet<JsonObject>();

const createImmutableResourceValue = (value: JsonValue): JsonValue => {
    if (isObject(value) && immutableResourceValues.has(value)) return value;
    const immutable = freezeResourceValue(cloneJsonValue(value), isObject);
    if (isObject(immutable)) immutableResourceValues.add(immutable);
    return immutable;
};

const createImmutableResourceCollectionValue = (record: JsonObject, field: string, items: Iterable<JsonObject>): JsonObject => {
    const { [field]: _previousItems, ...metadata } = record;
    const fields = requireRecord(createImmutableResourceValue(metadata), 'Resource collection metadata');
    const value = Object.freeze({ ...fields, [field]: Object.freeze(Array.from(items, createImmutableResourceValue)) });
    immutableResourceValues.add(value);
    return value;
};

export { createImmutableResourceCollectionValue, createImmutableResourceValue, freezeJsonValue };
