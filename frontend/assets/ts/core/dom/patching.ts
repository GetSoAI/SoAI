/* SoAI - Shared DOM patching primitives [frontend/assets/ts/core/dom/patching.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { reconcilePresenceExit } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { syncAttribute, syncAttributeValue, syncAttributes, syncClass, syncElementShellAttributes } from '@core/dom/elementShellSynchronization.ts';
import { applyTextContent } from '@core/dom/textContent.ts';
import { isHTMLElement } from '@core/typeGuards.ts';

const resolveHTMLElement = (selector: string, container: Element): HTMLElement | null => {
    const node = dom.resolve(selector, container);
    return node && isHTMLElement(node) ? node : null;
};

const syncTextContent = (target: HTMLElement, value: string): boolean => {
    return applyTextContent(target, value);
};

const syncStyleProperty = (target: HTMLElement | SVGElement, property: string, value: string): boolean => {
    if (target.style.getPropertyValue(property) === value) {
        return false;
    }
    target.style.setProperty(property, value);
    return true;
};

const syncElementShell = (inputArguments: { target: HTMLElement; source: HTMLElement; preservedAttributeNames?: ReadonlySet<string>; preservedStyleProperties?: ReadonlySet<string>; preservedClassNames?: ReadonlySet<string> }): boolean => {
    const changed = syncElementShellAttributes(inputArguments);
    reconcilePresenceExit(inputArguments.target, inputArguments.source);
    return changed;
};

const haveEqualChildNodes = (target: Element, source: Element): boolean => {
    if (target.childNodes.length !== source.childNodes.length) {
        return false;
    }
    for (let index = 0; index < target.childNodes.length; index += 1) {
        if (!target.childNodes[index]?.isEqualNode(source.childNodes[index] ?? null)) {
            return false;
        }
    }
    return true;
};

const replaceChildrenIfChanged = (target: Element, source: Element): boolean => {
    if (haveEqualChildNodes(target, source)) {
        return false;
    }
    target.replaceChildren(...Array.from(source.childNodes).map((node) => node.cloneNode(true)));
    return true;
};

export { haveEqualChildNodes, replaceChildrenIfChanged, resolveHTMLElement, syncAttribute, syncAttributeValue, syncAttributes, syncClass, syncElementShell, syncStyleProperty, syncTextContent };
