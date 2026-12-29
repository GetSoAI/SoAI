/* SoAI - Shared typed DOM resolver helpers [frontend/assets/ts/core/dom/typedElementResolver.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { narrowButton, narrowHTMLElement, narrowInput, narrowSelect, narrowTextarea, optionalButton, optionalHTMLElement, optionalInput } from '@core/dom/narrowElement.ts';
import type { DOMQueryRoot } from '@core/dom/types.ts';

interface RequiredElementHost {
    requireElement: (selector: string, context?: Element) => Element;
}

const requireElementFromHost = (host: RequiredElementHost, selector: string, context?: Element): Element => (context ? host.requireElement(selector, context) : host.requireElement(selector));

const requireResolvedButton = (host: RequiredElementHost, selector: string, label: string, context?: Element): HTMLButtonElement => narrowButton(requireElementFromHost(host, selector, context), label);

const requireResolvedSelect = (host: RequiredElementHost, selector: string, label: string, context?: Element): HTMLSelectElement => narrowSelect(requireElementFromHost(host, selector, context), label);

const optionalRootHTMLElement = (root: DOMQueryRoot, selector: string, label: string): HTMLElement | null => optionalHTMLElement(dom.resolve(selector, root), label);

const optionalRootButton = (root: DOMQueryRoot, selector: string, label: string): HTMLButtonElement | null => optionalButton(dom.resolve(selector, root), label);

const optionalRootInput = (root: DOMQueryRoot, selector: string, label: string): HTMLInputElement | null => optionalInput(dom.resolve(selector, root), label);

const requireRootHTMLElement = (root: DOMQueryRoot, selector: string, label: string): HTMLElement => {
    const element = dom.resolve(selector, root);
    if (!element) {
        throw new Error(`${label} is required for selector: ${selector}`);
    }
    return narrowHTMLElement(element, label);
};

const requireRootButton = (root: DOMQueryRoot, selector: string, label: string): HTMLButtonElement => {
    const element = dom.resolve(selector, root);
    if (!element) {
        throw new Error(`${label} is required for selector: ${selector}`);
    }
    return narrowButton(element, label);
};

const requireRootInput = (root: DOMQueryRoot, selector: string, label: string): HTMLInputElement => {
    const element = dom.resolve(selector, root);
    if (!element) {
        throw new Error(`${label} is required for selector: ${selector}`);
    }
    return narrowInput(element, label);
};

const resolveButtonList = (selector: string, root: DOMQueryRoot, label: string): HTMLButtonElement[] => {
    const buttons: HTMLButtonElement[] = [];
    dom.resolveAll(selector, root).forEach((element) => {
        buttons.push(narrowButton(element, label));
    });
    return buttons;
};

const resolveHTMLElementList = (selector: string, root: DOMQueryRoot, label: string): HTMLElement[] => {
    const elements: HTMLElement[] = [];
    dom.resolveAll(selector, root).forEach((element) => {
        elements.push(narrowHTMLElement(element, label));
    });
    return elements;
};

const resolveInputList = (selector: string, root: DOMQueryRoot, label: string): HTMLInputElement[] => {
    const elements: HTMLInputElement[] = [];
    dom.resolveAll(selector, root).forEach((element) => {
        elements.push(narrowInput(element, label));
    });
    return elements;
};

const resolveTextareaList = (selector: string, root: DOMQueryRoot, label: string): HTMLTextAreaElement[] => {
    const elements: HTMLTextAreaElement[] = [];
    dom.resolveAll(selector, root).forEach((element) => {
        elements.push(narrowTextarea(element, label));
    });
    return elements;
};

export { optionalRootButton, optionalRootHTMLElement, optionalRootInput, requireElementFromHost, requireResolvedButton, requireResolvedSelect, requireRootButton, requireRootHTMLElement, requireRootInput, resolveButtonList, resolveHTMLElementList, resolveInputList, resolveTextareaList };
