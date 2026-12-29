/* SoAI - Model detail page control layer parameter view manager state [frontend/assets/ts/pages/modeldetail/controllers/parameterviewmanager/state.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parseRequiredJsonText } from '@core/serialization/json.ts';
import { readCoercedFiniteNumberOrNullValue } from '@core/types/numberCoercionReaders.ts';
import { isArray, isNullOrUndefined, isNumber, isObject, isString } from '@core/typeGuards.ts';
import type { ParameterValue } from '@core/models/modelParameterTypes.ts';
import { resolveParameterValue } from '@pages/modeldetail/mappers/parameterValueNormalization.ts';
import type { ParameterStateManager } from '@pages/modeldetail/controllers/ParameterStateManager.ts';

type ArrayItemUpdateResult = { next: ParameterValue[]; isModified: boolean };

const normalizeParameterValue = (state: ParameterStateManager, parameterKey: string, rawValue: ParameterValue): ParameterValue => {
    const definition = state.getParameter(parameterKey)?.definition;
    const original = state.getOriginalParameter(parameterKey);
    if (rawValue === '' && definition?.type === 'string' && original?.currentValue === '' && !definition.requestDefaults) return '';
    if (rawValue === '' || isNullOrUndefined(rawValue) || (isNumber(rawValue) && Number.isNaN(rawValue))) {
        return null;
    }
    const type = definition?.type;
    const choices = definition?.choices;
    if (isString(rawValue) && isArray(choices)) {
        const matchingChoice = choices.find((choice) => String(choice) === rawValue);
        if (matchingChoice !== undefined) return matchingChoice;
    }
    if (type === 'integer') {
        const numericValue = readCoercedFiniteNumberOrNullValue(rawValue);
        return numericValue !== null && Number.isInteger(numericValue) ? numericValue : null;
    }
    if (type === 'float' || type === 'number') {
        return readCoercedFiniteNumberOrNullValue(rawValue);
    }
    if (type === 'boolean') {
        const checked = rawValue === true || rawValue === 'true';
        if (original && !definition?.requestDefaults) {
            const originalValue = original.currentValue ?? original.definition?.default;
            const originalChecked = originalValue === true || originalValue === 'true';
            if (checked === originalChecked) return original.currentValue ?? null;
        }
        return checked;
    }
    return rawValue;
};

const parseJsonParameterValue = (json: string): ParameterValue => {
    if (json.trim() === '') {
        return null;
    }
    const parsed = parseRequiredJsonText(json);
    if (parsed !== null && !isObject(parsed)) throw new TypeError('Object parameter requires a JSON object or null');
    return parsed;
};

const getArrayValueWithAppend = (state: ParameterStateManager, parameterKey: string): ParameterValue[] | null => {
    if (!parameterKey) {
        return null;
    }
    const parameter = state.getParameter(parameterKey);
    if (!parameter || parameter.definition?.valueCount !== undefined) return null;
    const current = resolveParameterValue(parameter);
    return [...(isArray(current) ? current : []), ''];
};

const getArrayValueWithRemoval = (state: ParameterStateManager, parameterKey: string, index: number): ParameterValue[] | null => {
    if (!parameterKey || !Number.isInteger(index) || index < 0) {
        return null;
    }
    const parameter = state.getParameter(parameterKey);
    if (!parameter || parameter.definition?.valueCount !== undefined) return null;
    const current = resolveParameterValue(parameter);
    if (!isArray(current) || index >= current.length) {
        return null;
    }
    return current.filter((_unusedValue, currentIndex) => currentIndex !== index);
};

const setArrayItemValue = (state: ParameterStateManager, parameterKey: string, index: number, value: ParameterValue): ArrayItemUpdateResult | null => {
    const parameter = state.getParameter(parameterKey);
    if (!parameter || !Number.isInteger(index)) {
        return null;
    }
    const current = resolveParameterValue(parameter);
    const values = isArray(current) ? current : [];
    const next = parameter.definition?.valueCount === undefined ? [...values] : Array.from({ length: parameter.definition.valueCount }, (_unusedValue, currentIndex) => values[currentIndex] ?? '');
    if (index < 0 || index >= next.length) return null;
    const itemType = parameter.definition?.itemType;
    if (itemType === 'integer') {
        const numericValue = readCoercedFiniteNumberOrNullValue(value);
        next[index] = numericValue !== null && Number.isInteger(numericValue) ? numericValue : null;
    } else if (itemType === 'float') {
        next[index] = readCoercedFiniteNumberOrNullValue(value);
    } else if (itemType === 'boolean') {
        next[index] = value === true || value === 'true';
    } else {
        next[index] = value;
    }
    const result = state.setParameterValue(parameterKey, next);
    if (!result) {
        return null;
    }
    return { next, isModified: result.isModified };
};

export { getArrayValueWithAppend, getArrayValueWithRemoval, normalizeParameterValue, parseJsonParameterValue, setArrayItemValue };
