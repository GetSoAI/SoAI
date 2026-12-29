/* SoAI - DOM element shell synchronization [frontend/assets/ts/core/dom/elementShellSynchronization.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ownsDynamicStyleClass } from '@core/dom/dynamicStyles.ts';

const EMPTY_PRESERVED_NAMES = new Set<string>();

const syncAttributeValue = (target: HTMLElement, name: string, value: string | null): boolean => {
    const currentValue = target.getAttribute(name);
    if (value === null) {
        if (currentValue === null) {
            return false;
        }
        target.removeAttribute(name);
        return true;
    }
    if (currentValue === value) {
        return false;
    }
    target.setAttribute(name, value);
    return true;
};

const syncAttribute = (inputArguments: { target: HTMLElement; source: HTMLElement; name: string }): boolean => {
    return syncAttributeValue(inputArguments.target, inputArguments.name, inputArguments.source.getAttribute(inputArguments.name));
};

const syncClass = (target: HTMLElement, source: HTMLElement, preservedClassNames: ReadonlySet<string> = EMPTY_PRESERVED_NAMES): boolean => {
    const sourceClasses = source.classList;
    const targetClasses = target.classList;
    let changed = false;
    for (const existingClass of Array.from(targetClasses)) {
        if (!sourceClasses.contains(existingClass) && !preservedClassNames.has(existingClass) && !ownsDynamicStyleClass(target, existingClass)) {
            targetClasses.remove(existingClass);
            changed = true;
        }
    }
    for (const requiredClass of Array.from(sourceClasses)) {
        if (!targetClasses.contains(requiredClass)) {
            targetClasses.add(requiredClass);
            changed = true;
        }
    }
    return changed;
};

const syncAttributes = (inputArguments: { target: HTMLElement; source: HTMLElement; preservedAttributeNames?: ReadonlySet<string>; preservedStyleProperties?: ReadonlySet<string> }): boolean => {
    const preservedAttributeNames = inputArguments.preservedAttributeNames ?? EMPTY_PRESERVED_NAMES;
    const preservedStyles = Array.from(inputArguments.preservedStyleProperties ?? [], (property) => ({ property, value: inputArguments.target.style.getPropertyValue(property), priority: inputArguments.target.style.getPropertyPriority(property) })).filter(({ value }) => value !== '');
    let changed = false;
    const sourceAttributeNames = new Set<string>();
    if (preservedStyles.length > 0 && !preservedAttributeNames.has('style')) {
        const style = inputArguments.target.ownerDocument.createElement('span').style;
        style.cssText = inputArguments.source.style.cssText;
        for (const { property, value, priority } of preservedStyles) style.setProperty(property, value, priority);
        changed = syncAttributeValue(inputArguments.target, 'style', style.cssText);
        sourceAttributeNames.add('style');
    }
    for (const attribute of Array.from(inputArguments.source.attributes)) {
        if (attribute.name === 'class' || sourceAttributeNames.has(attribute.name)) {
            continue;
        }
        sourceAttributeNames.add(attribute.name);
        if (preservedAttributeNames.has(attribute.name)) {
            continue;
        }
        if (syncAttribute({ target: inputArguments.target, source: inputArguments.source, name: attribute.name })) {
            changed = true;
        }
    }
    for (const attribute of Array.from(inputArguments.target.attributes)) {
        if (attribute.name === 'class') {
            continue;
        }
        if (preservedAttributeNames.has(attribute.name) || sourceAttributeNames.has(attribute.name)) {
            continue;
        }
        inputArguments.target.removeAttribute(attribute.name);
        changed = true;
    }
    return changed;
};

const syncElementShellAttributes = (inputArguments: { target: HTMLElement; source: HTMLElement; preservedAttributeNames?: ReadonlySet<string>; preservedStyleProperties?: ReadonlySet<string>; preservedClassNames?: ReadonlySet<string> }): boolean => {
    let changed = syncClass(inputArguments.target, inputArguments.source, inputArguments.preservedClassNames);
    if (syncAttributes(inputArguments)) {
        changed = true;
    }
    return changed;
};

export { syncAttribute, syncAttributeValue, syncAttributes, syncClass, syncElementShellAttributes };
