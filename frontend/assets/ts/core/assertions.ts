/* SoAI - Shared assertion primitives [frontend/assets/ts/core/assertions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isPlainObject } from '@core/typeGuards.ts';

interface AssertionRecord {
    [key: string]: AssertionValue;
}

type ErrorConstructor = new (message?: string) => Error;
type AssertionValue = string | number | boolean | bigint | symbol | CallableFunction | ErrorConstructor | AssertionRecord | readonly AssertionValue[] | null | undefined | void;
const isPlainAssertionObject = (value: AssertionValue): value is AssertionRecord => isPlainObject(value);

const assertNever = (value: never, message: string): never => {
    void value;
    throw new Error(message);
};

function assertNonNull<T>(value: T | null | undefined, description: string): asserts value is T {
    if (value === null || value === undefined) {
        throw new Error(`${description} cannot be null or undefined`);
    }
}

const requireNonNull = <T>(value: T | null | undefined, description: string): T => {
    assertNonNull(value, description);
    return value;
};

interface AssertNonEmptyStringOptions {
    ErrorType?: ErrorConstructor;
    message?: string;
}

const isErrorConstructor = (value: AssertionValue): value is ErrorConstructor => typeof value === 'function';

const assertNonEmptyString = (value: AssertionValue, description: string, options: AssertNonEmptyStringOptions = {}): string => {
    const ErrorType = isErrorConstructor(options.ErrorType) ? options.ErrorType : Error;
    const message = options.message ?? `${description} must be a non-empty string`;
    if (typeof value !== 'string') {
        throw new ErrorType(message);
    }
    const trimmed = value.trim();
    if (!trimmed) {
        throw new ErrorType(message);
    }
    return trimmed;
};

interface RequireValueOptions {
    ErrorType?: ErrorConstructor;
    message?: string;
}

const requireFiniteNumber = (value: AssertionValue, description: string, options: RequireValueOptions = {}): number => {
    const ErrorType = isErrorConstructor(options.ErrorType) ? options.ErrorType : Error;
    const message = options.message ?? `${description} must be a finite number`;
    if (typeof value !== 'number' || !Number.isFinite(value)) {
        throw new ErrorType(message);
    }
    return value;
};

const requirePlainObject = (value: AssertionValue, description: string, options: RequireValueOptions = {}): AssertionRecord => {
    const ErrorType = isErrorConstructor(options.ErrorType) ? options.ErrorType : Error;
    const message = options.message ?? `${description} must be a plain record`;
    if (!isPlainAssertionObject(value)) {
        throw new ErrorType(message);
    }
    return value;
};

const requireBooleanValue = (value: AssertionValue, description: string, options: RequireValueOptions = {}): boolean => {
    const ErrorType = isErrorConstructor(options.ErrorType) ? options.ErrorType : Error;
    const message = options.message ?? `${description} must be boolean`;
    if (typeof value !== 'boolean') {
        throw new ErrorType(message);
    }
    return value;
};

export { requireFiniteNumber, requirePlainObject, requireBooleanValue, assertNonNull, requireNonNull, assertNonEmptyString, assertNever };

export type { AssertNonEmptyStringOptions, AssertionValue, AssertionRecord };
