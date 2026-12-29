/* SoAI - Shared button press motion [frontend/assets/ts/core/animations/pressMotion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parseMaxCssDurationMs } from '@core/animations/parseMaxCssDurationMs.ts';
import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';

interface PressMotionTokens {
    pressDurationMs: number;
    releaseDurationMs: number;
    pressEasing: string;
    releaseEasing: string;
    travelPx: number;
    minScale: number;
    brightness: number;
}

interface PressCycle {
    press: Animation;
    release: Animation | null;
    pressedAt: number;
    tokens: PressMotionTokens;
    scale: number;
}

const PRESSABLE_SELECTOR = "button, input[type='button'], input[type='submit'], input[type='reset'], [role='button'], .ui-button";
const DISABLED_SELECTOR = ":disabled, [aria-disabled='true']";
const FIELD_SELECTOR = "input:not([type='button'], [type='submit'], [type='reset']), textarea, select, [contenteditable='true']";
const FALLBACK_EASING = 'ease';
const cycles = new WeakMap<Element, PressCycle>();

const readTokenNumber = (style: CSSStyleDeclaration, name: string, fallback: number): number => {
    const value = Number.parseFloat(style.getPropertyValue(name));
    return Number.isFinite(value) ? value : fallback;
};

const readPressMotionTokens = (element: Element, style: CSSStyleDeclaration): PressMotionTokens => ({
    pressDurationMs: scaleAnimationDurationMs(parseMaxCssDurationMs(style.getPropertyValue('--press-in-duration').trim()), element),
    releaseDurationMs: scaleAnimationDurationMs(parseMaxCssDurationMs(style.getPropertyValue('--press-release-duration').trim()), element),
    pressEasing: style.getPropertyValue('--ease-press-in').trim() || FALLBACK_EASING,
    releaseEasing: style.getPropertyValue('--ease-press-release').trim() || FALLBACK_EASING,
    travelPx: readTokenNumber(style, '--press-travel', 0),
    minScale: readTokenNumber(style, '--press-scale-min', 1),
    brightness: readTokenNumber(style, '--press-brightness', 1)
});

const resolvePressTarget = (target: EventTarget | null): HTMLElement | null => {
    if (!(target instanceof Element) || target.closest(FIELD_SELECTOR)) return null;
    const control = target.closest(PRESSABLE_SELECTOR);
    return control instanceof HTMLElement && !control.matches(DISABLED_SELECTOR) ? control : null;
};

const cancelCycle = (element: Element): void => {
    const cycle = cycles.get(element);
    if (!cycle) return;
    cycle.press.cancel();
    cycle.release?.cancel();
    cycles.delete(element);
};

const pressElement = (element: HTMLElement, timestamp: number): void => {
    const view = element.ownerDocument.defaultView;
    cancelCycle(element);
    if (!view) return;
    const tokens = readPressMotionTokens(element, view.getComputedStyle(element));
    const size = Math.max(element.offsetWidth, element.offsetHeight);
    if (!tokens.pressDurationMs || !tokens.releaseDurationMs || !size) return;
    const scale = Math.max(tokens.minScale, 1 - (2 * tokens.travelPx) / size);
    const press = element.animate(
        [
            { transform: 'scale(1)', filter: 'brightness(1)' },
            { transform: `scale(${scale})`, filter: `brightness(${tokens.brightness})` }
        ],
        { duration: tokens.pressDurationMs, easing: tokens.pressEasing, fill: 'forwards', composite: 'add' }
    );
    cycles.set(element, { press, release: null, pressedAt: timestamp, tokens, scale });
};

const releaseElement = (element: Element, timestamp: number): void => {
    const cycle = cycles.get(element);
    if (!cycle || cycle.release) return;
    const { tokens, scale } = cycle;
    const release = element.animate(
        [
            { transform: 'scale(1)', filter: 'brightness(1)' },
            { transform: `scale(${1 / scale})`, filter: `brightness(${1 / tokens.brightness})` }
        ],
        { duration: tokens.releaseDurationMs, easing: tokens.releaseEasing, delay: Math.max(0, tokens.pressDurationMs - (timestamp - cycle.pressedAt)), fill: 'forwards', composite: 'add' }
    );
    cycle.release = release;
    release.addEventListener('finish', (): void => {
        if (cycles.get(element) === cycle) cancelCycle(element);
    });
};

const bindPressMotion = (documentRef: Document): (() => void) => {
    const pressedByPointer = new Map<number, Element>();
    let keyboardPressed: Element | null = null;
    const releaseAll = (event: Event): void => {
        for (const element of pressedByPointer.values()) releaseElement(element, event.timeStamp);
        pressedByPointer.clear();
        if (keyboardPressed) releaseElement(keyboardPressed, event.timeStamp);
        keyboardPressed = null;
    };
    const pointerDown = (event: Event): void => {
        if (!(event instanceof PointerEvent) || event.button !== 0 || event.defaultPrevented) return;
        const element = resolvePressTarget(event.target);
        if (!element) return;
        pressedByPointer.set(event.pointerId, element);
        pressElement(element, event.timeStamp);
    };
    const pointerUp = (event: Event): void => {
        if (!(event instanceof PointerEvent)) return;
        const element = pressedByPointer.get(event.pointerId);
        if (!element) return;
        pressedByPointer.delete(event.pointerId);
        releaseElement(element, event.timeStamp);
    };
    const keyDown = (event: Event): void => {
        if (!(event instanceof KeyboardEvent) || event.repeat || (event.key !== ' ' && event.key !== 'Enter')) return;
        const element = resolvePressTarget(event.target);
        if (!element || element !== event.target) return;
        pressElement(element, event.timeStamp);
        if (event.key === 'Enter') {
            releaseElement(element, event.timeStamp);
            return;
        }
        keyboardPressed = element;
    };
    const keyUp = (event: Event): void => {
        if (!(event instanceof KeyboardEvent) || event.key !== ' ' || !keyboardPressed) return;
        releaseElement(keyboardPressed, event.timeStamp);
        keyboardPressed = null;
    };
    const view = documentRef.defaultView;
    return bindEventGroup([{ target: documentRef, type: 'pointerdown', listener: pointerDown }, ...['pointerup', 'pointercancel'].map((type) => ({ target: documentRef, type, listener: pointerUp, options: true })), { target: documentRef, type: 'keydown', listener: keyDown, options: true }, { target: documentRef, type: 'keyup', listener: keyUp, options: true }, { target: documentRef, type: 'visibilitychange', listener: releaseAll }, ...(view ? ['blur', 'pagehide'].map((type) => ({ target: view, type, listener: releaseAll })) : [])]);
};

export { bindPressMotion };
