/* SoAI - Shared client data hub validation [frontend/assets/ts/core/data/clientdatahub/guards.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isArray, isBoolean, isNullOrUndefined, isNumber, isPlainObject, isString } from '@core/typeGuards.ts';

import type { ResourceFieldValue, ResourceIncomingValue, ResourceItem } from '@core/data/clientdatahub/types.ts';

const isResourceFieldValue = (value: ResourceIncomingValue): value is ResourceFieldValue => {
    return isNullOrUndefined(value) || isString(value) || isNumber(value) || isBoolean(value) || isArray(value) || isPlainObject(value);
};

const normalizeResourceItem = (entry: ResourceIncomingValue, context: string): ResourceItem => {
    if (!isPlainObject(entry)) {
        throw new TypeError(`${context} must be a plain object`);
    }
    const normalized: ResourceItem = {};
    for (const [key, value] of Object.entries(entry)) {
        if (!isResourceFieldValue(value)) {
            throw new TypeError(`${context}.${key} must be a resource field value`);
        }
        normalized[key] = value;
    }
    return normalized;
};

const normalizeResourceItemList = (value: ResourceIncomingValue, context: string): ResourceItem[] => {
    if (!isArray(value)) {
        return [];
    }
    const results: ResourceItem[] = [];
    for (let index = 0; index < value.length; index += 1) {
        const entry = value[index];
        if (!isPlainObject(entry)) {
            throw new TypeError(`${context}: item at index ${index} must be a plain object`);
        }
        results.push(normalizeResourceItem(entry, `${context}: item at index ${index}`));
    }
    return results;
};

const normalizeResourceKey = (key: string): string => {
    if (isString(key) && key.trim()) {
        return key.trim();
    }
    throw new Error('ClientDataHub resource key must be a non-empty string');
};

export { normalizeResourceItem, normalizeResourceItemList, normalizeResourceKey };
