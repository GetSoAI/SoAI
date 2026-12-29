/* SoAI - Shared notifications value parsing [frontend/assets/ts/core/notifications/valueParsing.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';
import type { NotificationLink, NotificationLinkType, NotificationRecordType } from '@core/notifications/types.ts';
import { isPlainObject, isString } from '@core/typeGuards.ts';

const NOTIFICATION_LINK_KEYS: ReadonlySet<string> = Object.freeze(new Set(['link_type', 'value']));

const assertAllowedNotificationKeys = (value: Record<string, JsonValue>, allowed: ReadonlySet<string>, label: string): void => {
    for (const key of Object.keys(value)) {
        if (!allowed.has(key)) {
            throw new TypeError(`${label} includes unsupported field: ${key}`);
        }
    }
};

const parseNotificationRecordType = (value: JsonValue | undefined): NotificationRecordType | null => {
    if (value === 'info' || value === 'success' || value === 'warning' || value === 'error') {
        return value;
    }
    return null;
};

const parseNotificationLinkType = (value: JsonValue | undefined): NotificationLinkType | null => {
    if (value === 'url' || value === 'conversation' || value === 'automation_run') {
        return value;
    }
    return null;
};

const parseNotificationLink = (value: JsonValue | undefined, options: { strict: boolean; label: string }): NotificationLink | null => {
    if (value == null) {
        return null;
    }
    if (!isPlainObject(value)) {
        throw new TypeError(`${options.label} must be an object or null`);
    }
    if (options.strict) {
        assertAllowedNotificationKeys(value, NOTIFICATION_LINK_KEYS, options.label);
    }
    const linkType = parseNotificationLinkType(value['link_type']);
    if (linkType === null) {
        throw new TypeError(`${options.label}.link_type is invalid`);
    }
    const linkValue = value['value'];
    if (!isString(linkValue) || !linkValue.trim()) {
        throw new TypeError(`${options.label}.value must be a non-empty string`);
    }
    return { linkType: linkType, value: linkValue.trim() };
};

const hasNoParameters = (parameters: JsonValue | null | undefined): boolean => parameters == null || (isPlainObject(parameters) && Object.keys(parameters).length === 0);

const parseSingleStringParameter = (parameters: JsonValue | null | undefined, key: string): Record<string, string> | null => {
    if (!isPlainObject(parameters)) {
        return null;
    }
    const keys = Object.keys(parameters);
    if (keys.length !== 1 || keys[0] !== key) {
        return null;
    }
    const value = parameters[key];
    if (!isString(value) || !value.trim()) {
        return null;
    }
    return { [key]: value.trim() };
};

const parseOrderedStringParameters = (parameters: JsonValue | null | undefined, keys: readonly string[]): Record<string, string> | null => {
    if (!isPlainObject(parameters)) {
        return null;
    }
    const sortedKeys = Object.keys(parameters).sort((left, right) => left.localeCompare(right, 'en'));
    const expectedKeys = [...keys].sort((left, right) => left.localeCompare(right, 'en'));
    if (sortedKeys.length !== expectedKeys.length || sortedKeys.some((key, index) => key !== expectedKeys[index])) {
        return null;
    }
    const parsed: Record<string, string> = {};
    for (const key of expectedKeys) {
        const value = parameters[key];
        if (!isString(value) || !value.trim()) {
            return null;
        }
        parsed[key] = value.trim();
    }
    return parsed;
};

export { assertAllowedNotificationKeys, hasNoParameters, parseNotificationLink, parseNotificationLinkType, parseNotificationRecordType, parseOrderedStringParameters, parseSingleStringParameter };
