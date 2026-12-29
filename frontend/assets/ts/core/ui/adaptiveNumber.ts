/* SoAI - Shared UI adaptive number [frontend/assets/ts/core/ui/adaptiveNumber.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { formatCompactNumber } from '@core/primitives/compactNumber.ts';
import { dom } from '@core/dom/dom.ts';
import { reconcileElementChildrenFromTrustedHtml } from '@core/dom/childNodeReconciliation.ts';
import { syncAttributeValue, syncClass } from '@core/dom/patching.ts';
import { fitTextToWidth } from '@core/layout/textFitting.ts';
import { securityApi, toTrustedUiHtml } from '@core/security/public.ts';
import { isHTMLElement } from '@core/typeGuards.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';

type AdaptiveNumberHost = PageDomOwnerHost;

const ADAPTIVE_NUMBER_SELECTOR = '.ui-adaptive-number';

const renderAdaptiveNumber = (fullValue: string, compactValue: string, className: string = 'ui-adaptive-number'): string => {
    const escapedFullText = securityApi.escapeHtml(fullValue);
    const escapedFullValue = securityApi.escapeAttribute(fullValue);
    const escapedCompactValue = securityApi.escapeAttribute(compactValue);
    const escapedClassName = securityApi.escapeAttribute(className);
    return `<span class="${escapedClassName}" data-full-value="${escapedFullValue}" data-compact-value="${escapedCompactValue}" data-tooltip="${escapedFullValue}">${escapedFullText}</span>`;
};

const applyAdaptiveNumbers = (root: Element | Document, selector = ADAPTIVE_NUMBER_SELECTOR, layoutChanged = true): void => {
    dom.flush();
    const entries = dom
        .resolveAll(selector, root)
        .filter(isHTMLElement)
        .flatMap((element) => {
            const fullValue = dom.getData(element, 'fullValue');
            if (fullValue === null || !isHTMLElement(element.parentElement)) return [];
            return [{ element, fullValue, compactValue: dom.getData(element, 'compactValue') ?? fullValue, className: element.className }];
        });
    fitTextToWidth(entries, { layoutChanged, includeParentOverflow: true });
};

const updateAdaptiveNumber = (host: AdaptiveNumberHost, element: HTMLElement, fullValue: string, compactValue: string, className: string = 'ui-adaptive-number'): void => {
    host.pageDom.flush();
    patchAdaptiveNumber(element, fullValue, compactValue, className);
};

const updateAdaptiveCount = (element: Element, value: number, fullValue: string = String(value)): void => {
    dom.flush();
    patchAdaptiveNumber(element, fullValue, Math.abs(value) >= 1000 ? formatCompactNumber(value) : fullValue, 'ui-adaptive-number');
};

const patchAdaptiveNumber = (element: Element, fullValue: string, compactValue: string, className: string): void => {
    const number = element.firstElementChild;
    if (isHTMLElement(number) && number.matches(ADAPTIVE_NUMBER_SELECTOR) && element.childNodes.length === 1) {
        if (number.className !== className) {
            const shell = element.ownerDocument.createElement('span');
            shell.className = className;
            syncClass(number, shell);
        }
        syncAttributeValue(number, 'data-full-value', fullValue);
        syncAttributeValue(number, 'data-compact-value', compactValue);
        syncAttributeValue(number, 'data-tooltip', fullValue);
    } else {
        reconcileElementChildrenFromTrustedHtml({ target: element, html: toTrustedUiHtml(renderAdaptiveNumber(fullValue, compactValue, className)) });
    }
    applyAdaptiveNumbers(element, ADAPTIVE_NUMBER_SELECTOR, false);
};

export { applyAdaptiveNumbers, updateAdaptiveCount, renderAdaptiveNumber, updateAdaptiveNumber };
