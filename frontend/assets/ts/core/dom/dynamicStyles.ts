/* SoAI - Shared cached dynamic CSS and explicitly owned element style lifetimes [frontend/assets/ts/core/dom/dynamicStyles.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { getDomDocument, getDomWindow } from '@core/dom/domEnvironment.ts';
import { isElementNode, isFunction } from '@core/typeGuards.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { getCspNonce } from '@core/security/cspNonce.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';

interface OwnedStyleRule {
    className: string;
    sheet: CSSStyleSheet;
    rule: CSSRule;
}

interface StyleState {
    className: string;
    value: string;
    ownedRule: OwnedStyleRule | null;
}

interface ElementStyleScope {
    released: boolean;
    rules: Set<OwnedStyleRule>;
}

const STYLE_NAMESPACE = 'soai-style';
const dynamicStyleRuleCache = new Map<string, string>();
const elementStyleState = new WeakMap<Element, Map<string, StyleState>>();
const elementStyleScopes = new WeakMap<Element, ElementStyleScope>();
let nextOwnedStyleId = 0;
let dynamicStyleSheet: CSSStyleSheet | null = null;
let dynamicStyleElement: HTMLStyleElement | null = null;

const toNormalizedCssValue = (value: string | null): string => toTrimmedString(value);

const normalizeCssPropertyName = (property: string): string | null => {
    const raw = toNormalizedCssValue(property);
    if (!raw) return null;
    if (raw.startsWith('--')) return raw;
    if (raw.includes('-')) return raw.toLowerCase();
    return raw
        .replace(/([A-Z])/g, '-$1')
        .toLowerCase()
        .replace(/^-/, '');
};

const sanitizeCssValue = (value: string | null): string | null => {
    const raw = toNormalizedCssValue(value);
    if (!raw) return null;
    return raw.replace(/[\n\r]+/g, ' ');
};

const ensureDynamicStyleSheet = (): CSSStyleSheet | null => {
    if (dynamicStyleSheet) return dynamicStyleSheet;

    const doc = getDomDocument();
    if (!doc?.head || dynamicStyleElement) {
        return dynamicStyleSheet;
    }

    try {
        dynamicStyleElement = doc.createElement('style');
        const nonce = getCspNonce({ document: doc });
        if (nonce) {
            dynamicStyleElement.nonce = nonce;
        }
        dynamicStyleElement.textContent = ':where(:root) {}';
        doc.head.appendChild(dynamicStyleElement);
        dynamicStyleSheet = dynamicStyleElement.sheet;
    } catch (error) {
        const runtimeError = ensureError(error);
        errorHandler.warn('DOM', 'Failed to initialize dynamic stylesheet.', runtimeError);
        dynamicStyleElement = null;
    }
    return dynamicStyleSheet;
};

const releaseOwnedStyleRule = (scope: ElementStyleScope, ownedRule: OwnedStyleRule): void => {
    const rules = ownedRule.sheet.cssRules;
    for (let index = rules.length - 1; index >= 0; index -= 1) {
        if (rules[index] === ownedRule.rule) {
            ownedRule.sheet.deleteRule(index);
            break;
        }
    }
    scope.rules.delete(ownedRule);
};

const createDynamicStyleScope = (element: Element): (() => void) => {
    if (!isElementNode(element) || elementStyleScopes.has(element) || elementStyleState.has(element)) {
        throw new Error('Dynamic style scope requires an unowned element without dynamic styles');
    }
    const scope: ElementStyleScope = { released: false, rules: new Set() };
    elementStyleScopes.set(element, scope);
    return () => {
        scope.released = true;
        const failures: Error[] = [];
        for (const ownedRule of scope.rules) {
            runCleanupStepCollectingFailure(() => element.classList.remove(ownedRule.className), failures);
            runCleanupStepCollectingFailure(() => releaseOwnedStyleRule(scope, ownedRule), failures);
        }
        elementStyleState.delete(element);
        throwCollectedCleanupFailures(failures);
    };
};

const removeDynamicStyle = (element: Element, propertyKey: string): void => {
    const state = elementStyleState.get(element);
    if (!state) return;

    const existing = state.get(propertyKey);
    if (!existing) return;
    if (!element.classList) {
        throw new Error('Element.classList is required for dynamic styles');
    }

    element.classList.remove(existing.className);
    state.delete(propertyKey);
    if (state.size === 0) {
        elementStyleState.delete(element);
    }
    const scope = elementStyleScopes.get(element);
    if (scope && existing.ownedRule) releaseOwnedStyleRule(scope, existing.ownedRule);
};

const insertDynamicStyleRule = (sheet: CSSStyleSheet, className: string, propertyKey: string, cssValue: string): number => {
    const finalValue = cssValue.includes('!important') ? cssValue : `${cssValue} !important`;
    try {
        return sheet.insertRule(`.${className}{${propertyKey}: ${finalValue};}`, sheet.cssRules.length);
    } catch (error) {
        const runtimeError = ensureError(error);
        errorHandler.warn('DOM', `Failed to register style rule for ${propertyKey}`, runtimeError);
        throw runtimeError;
    }
};

const registerDynamicStyleRule = (propertyKey: string, cssValue: string): string | null => {
    const key = `${propertyKey}:${cssValue}`;
    const cached = dynamicStyleRuleCache.get(key);
    if (cached) return cached;

    const sheet = ensureDynamicStyleSheet();
    if (!sheet) return null;

    const className = `${STYLE_NAMESPACE}-${(dynamicStyleRuleCache.size + 1).toString(36)}`;
    insertDynamicStyleRule(sheet, className, propertyKey, cssValue);
    dynamicStyleRuleCache.set(key, className);
    return className;
};

const registerOwnedStyleRule = (scope: ElementStyleScope, propertyKey: string, cssValue: string): OwnedStyleRule | null => {
    const sheet = ensureDynamicStyleSheet();
    if (!sheet) return null;
    nextOwnedStyleId += 1;
    const className = `${STYLE_NAMESPACE}-owned-${nextOwnedStyleId.toString(36)}`;
    const rule = sheet.cssRules[insertDynamicStyleRule(sheet, className, propertyKey, cssValue)];
    if (!rule) throw new Error('Dynamic style rule is unavailable after insertion');
    const ownedRule = { className, sheet, rule };
    scope.rules.add(ownedRule);
    return ownedRule;
};

const applyDynamicStyle = (element: Element, property: string, value: string | null): void => {
    if (!isElementNode(element)) return;
    const scope = elementStyleScopes.get(element);
    if (scope?.released) return;

    if (!element.classList) {
        throw new Error('Element.classList is required for dynamic styles');
    }

    const propertyKey = normalizeCssPropertyName(property);
    if (!propertyKey) return;

    if (value === null || value === undefined || value === '') {
        removeDynamicStyle(element, propertyKey);
        return;
    }

    const cssValue = sanitizeCssValue(value);
    if (!cssValue) {
        removeDynamicStyle(element, propertyKey);
        return;
    }

    const state = elementStyleState.get(element) ?? new Map<string, StyleState>();
    const existing = state.get(propertyKey);
    if (scope && existing?.value === cssValue) return;
    const ownedRule = scope ? registerOwnedStyleRule(scope, propertyKey, cssValue) : null;
    const className = scope ? (ownedRule?.className ?? null) : registerDynamicStyleRule(propertyKey, cssValue);
    if (!className || existing?.className === className) return;

    if (existing) {
        element.classList.remove(existing.className);
    }

    element.classList.add(className);
    state.set(propertyKey, { className, value: cssValue, ownedRule });
    elementStyleState.set(element, state);
    if (scope && existing?.ownedRule) releaseOwnedStyleRule(scope, existing.ownedRule);
};

const ownsDynamicStyleClass = (element: Element, className: string): boolean => {
    const state = elementStyleState.get(element);
    if (!state) return false;
    for (const style of state.values()) {
        if (style.className === className) return true;
    }
    return false;
};

const getDynamicStyleValue = (element: Element, property: string): string => {
    if (!isElementNode(element)) return '';
    const propertyKey = normalizeCssPropertyName(property);
    if (!propertyKey) return '';

    const state = elementStyleState.get(element);
    if (state?.has(propertyKey)) {
        return state.get(propertyKey)?.value ?? '';
    }

    const win = getDomWindow();
    if (isFunction(win?.getComputedStyle)) {
        return win.getComputedStyle(element).getPropertyValue(propertyKey) ?? '';
    }

    return '';
};

const captureMutableStyleDeclarations = (element: HTMLElement | SVGElement): Readonly<Record<string, string>> | null => {
    const state = elementStyleState.get(element);
    const hasInlineStyles = element.hasAttribute('style');
    if (!state && !hasInlineStyles) return null;
    const declarations: Record<string, string> = {};
    if (state) {
        for (const [property, style] of state) {
            if (style.ownedRule !== null) declarations[property] = style.value;
        }
    }
    if (hasInlineStyles) {
        let computed: CSSStyleDeclaration | null = null;
        for (const property of Array.from(element.style)) {
            const priority = element.style.getPropertyPriority(property);
            if (state?.has(property) && priority !== 'important') continue;
            let value = element.style.getPropertyValue(property);
            if (priority !== 'important' || value === '') {
                computed ??= getComputedStyleStrict(element);
                value = computed.getPropertyValue(property) || value;
            }
            declarations[property] = `${value}${priority ? ' !important' : ''}`;
        }
    }
    return Object.keys(declarations).length > 0 ? declarations : null;
};

export { ownsDynamicStyleClass, applyDynamicStyle, createDynamicStyleScope, getDynamicStyleValue, captureMutableStyleDeclarations };
