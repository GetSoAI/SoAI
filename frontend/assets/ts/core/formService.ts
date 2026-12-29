/* SoAI - Shared frontend form service [frontend/assets/ts/core/formService.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { readFiniteInputValueOrNull } from '@core/dom/formValues.ts';
import { setControlValidity } from '@core/dom/formValidity.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { parseRequiredJsonText } from '@core/serialization/json.ts';
import { updateToggleLabel } from '@core/toggleSwitch.ts';
import { isFunction, isInstanceOf } from '@core/typeGuards.ts';
import { isJsonValue, type JsonValue } from '@core/types/jsonValues.ts';

if (!isFunction(ResourceTracker)) {
    throw new Error('ResourceTracker must load before FormService');
}

interface ChangeData {
    element: HTMLElement;
    path: string;
    value: JsonValue | undefined;
    hasChanges: boolean;
    valid: boolean;
    composing?: boolean;
}

type ChangeHandler = (data: ChangeData) => void;

const SETTINGS_VALIDITY_OWNER_SELECTOR = '.setting-item';

const isFormControlValueValid = (element: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement): boolean => {
    if (isInstanceOf(element, HTMLInputElement) && element.type === 'number') {
        return element.validity.valid;
    }
    return true;
};

interface ConfigurationManager {
    updateValue: (path: string, value: JsonValue) => void;
    hasChanges: boolean;
}

class FormManager {
    container: HTMLElement;
    changeHandlers: Set<ChangeHandler>;
    resources: ResourceTracker;

    constructor(container: HTMLElement) {
        this.container = container;
        this.changeHandlers = new Set();
        this.resources = new ResourceTracker();
    }

    bindToConfiguration(configManager: ConfigurationManager): () => void {
        if (!configManager) {
            throw new Error('Configuration manager is required');
        }

        this.setupFormListeners(configManager);
        return () => this.cleanup();
    }

    setupFormListeners(configManager: ConfigurationManager): void {
        const composing = new WeakSet<Element>();
        const handleChange = (event: Event): void => {
            const htmlElement = event.target;
            if (!(isInstanceOf(htmlElement, HTMLInputElement) || isInstanceOf(htmlElement, HTMLTextAreaElement) || isInstanceOf(htmlElement, HTMLSelectElement))) return;
            if (event.type === 'input' && isInstanceOf(htmlElement, HTMLInputElement) && (htmlElement.type === 'checkbox' || htmlElement.type === 'radio')) return;
            if (event.type === 'compositionstart') composing.add(htmlElement);
            if (event.type === 'compositionend') composing.delete(htmlElement);
            const path = dom.getData(htmlElement, 'path');
            if (!path) return;
            if (composing.has(htmlElement)) {
                this.notifyChange({ element: htmlElement, path, value: undefined, hasChanges: configManager.hasChanges, valid: false, composing: true });
                return;
            }

            if (isInstanceOf(htmlElement, HTMLInputElement) && htmlElement.type === 'checkbox') {
                updateToggleLabel(htmlElement);
            }

            if (!isFormControlValueValid(htmlElement)) {
                setControlValidity(htmlElement, false, SETTINGS_VALIDITY_OWNER_SELECTOR);
                this.notifyChange({ element: htmlElement, path, value: undefined, hasChanges: configManager.hasChanges, valid: false });
                return;
            }

            let value: JsonValue;
            try {
                value = this.extractElementValue(htmlElement);
            } catch (error) {
                const runtimeError = ensureError(error);
                errorHandler.debug('FormService', 'Form value validation failed', runtimeError);
                setControlValidity(htmlElement, false, SETTINGS_VALIDITY_OWNER_SELECTOR);
                this.notifyChange({ element: htmlElement, path, value: undefined, hasChanges: configManager.hasChanges, valid: false });
                return;
            }
            if (!isJsonValue(value)) {
                throw new Error('Form configuration value must be JSON-compatible');
            }
            configManager.updateValue(path, value);
            setControlValidity(htmlElement, true, SETTINGS_VALIDITY_OWNER_SELECTOR);
            this.notifyChange({ element: htmlElement, path, value, hasChanges: configManager.hasChanges, valid: true });
        };
        for (const type of ['compositionstart', 'compositionend', 'input', 'change']) {
            this.resources.addEventListener(this.container, type, handleChange, { capture: true });
        }
    }

    extractElementValue(element: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement): JsonValue {
        if (isInstanceOf(element, HTMLInputElement) && element.type === 'checkbox') {
            return element.checked;
        }
        if (dom.hasClass(element, 'setting-json')) {
            try {
                return parseRequiredJsonText(element.value);
            } catch (error) {
                const message = error instanceof SyntaxError ? error.message : 'Invalid JSON';
                throw new Error(`Invalid JSON value: ${message}`);
            }
        }
        if (isInstanceOf(element, HTMLInputElement) && element.type === 'number') {
            const number = readFiniteInputValueOrNull(element);
            if (number === null) {
                throw new Error('Invalid number value');
            }
            return number;
        }
        return element.value;
    }

    onChange(handler: ChangeHandler): () => void {
        if (!isFunction(handler)) {
            throw new Error('Handler must be a function');
        }
        this.changeHandlers.add(handler);
        return () => this.changeHandlers.delete(handler);
    }

    notifyChange(data: ChangeData): void {
        this.changeHandlers.forEach((handler) => handler(data));
    }

    cleanup(): void {
        this.resources?.cleanup();
        this.changeHandlers.clear();
    }
}

export { FormManager };
