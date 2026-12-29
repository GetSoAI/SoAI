/* SoAI - Rendered tooltip label visibility [frontend/assets/ts/core/ui/tooltips/tooltipOverflow.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { collapseWhitespace } from '@core/primitives/text.ts';

const TOOLTIP_OVERFLOW_ATTRIBUTE = 'data-tooltip-overflow';

const isElementClipped = (element: Element): boolean => {
    if (element.scrollWidth > element.clientWidth && element.ownerDocument.defaultView?.getComputedStyle(element).overflowX !== 'visible') return true;
    if (element.scrollHeight <= element.clientHeight) return false;
    const style = element.ownerDocument.defaultView?.getComputedStyle(element);
    return ['line-clamp', '-webkit-line-clamp'].some((property) => Number.parseInt(style?.getPropertyValue(property) ?? '', 10) > 0);
};

const hasClippedLabel = (element: Element, label: string): boolean => {
    if (isElementClipped(element)) return true;
    for (const child of element.children) {
        if (!(child instanceof HTMLElement) || child.matches('[hidden], .visually-hidden, .ui-icon')) continue;
        const text = collapseWhitespace(child.textContent ?? '');
        if ((!text || label.includes(text) || text.includes(label)) && hasClippedLabel(child, label)) return true;
    }
    return false;
};

const shouldSuppressOverflowTooltip = (target: Element, text: string): boolean => {
    const label = collapseWhitespace(text);
    if (target.getAttribute('aria-busy') === 'true' && label !== collapseWhitespace(target.textContent ?? '')) return false;
    if (target.getAttribute(TOOLTIP_OVERFLOW_ATTRIBUTE) !== '') {
        if (!(target instanceof HTMLElement)) return false;
        const rendered = target instanceof HTMLInputElement ? target.value || target.placeholder : (target.innerText ?? target.textContent ?? '');
        if (target.getAttribute(TOOLTIP_OVERFLOW_ATTRIBUTE) === 'text' && !target.hasAttribute('data-tooltip')) return !hasClippedLabel(target, label);
        if (collapseWhitespace(rendered) !== label) {
            for (const child of target.children) {
                if (!(child instanceof HTMLElement) || child.matches('[hidden], .visually-hidden, .ui-icon')) continue;
                if (collapseWhitespace(child.innerText ?? child.textContent ?? '') !== label) continue;
                const style = child.ownerDocument.defaultView?.getComputedStyle(child);
                if (style?.display === 'none' || style?.visibility === 'hidden' || style?.opacity === '0') continue;
                return !hasClippedLabel(child, label);
            }
            return false;
        }
    }
    return !hasClippedLabel(target, label);
};

export { TOOLTIP_OVERFLOW_ATTRIBUTE, shouldSuppressOverflowTooltip };
