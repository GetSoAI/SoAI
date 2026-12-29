/* SoAI - Shared shimmer text markup [frontend/assets/ts/core/ui/media/shimmerText.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue, syncTextContent } from '@core/dom/patching.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { uiAttr, uiHtml } from '@core/security/uiHtml.ts';

const LABEL_CLASS = 'ui-shimmer-text__label';
const PREVIOUS_TEXT_ATTRIBUTE = 'data-previous-text';
const NEXT_TEXT_ATTRIBUTE = 'data-next-text';
const SHIMMER_TEXT_ENTER_ANIMATION = 'ui-shimmer-text-enter';
const NUMBERS = /\p{Decimal_Number}+/gu;

const differsBeyondNumbers = (previous: string, next: string): boolean => previous.replace(NUMBERS, '#') !== next.replace(NUMBERS, '#');

const renderShimmerText = (text: string, className = ''): TrustedHtml => uiHtml`<span class="${uiAttr(`ui-shimmer-text${className === '' ? '' : ` ${className}`}`)}" dir="auto" data-text="${uiAttr(text)}"><span class="${LABEL_CLASS}">${text}</span></span>`;

const applyDirectly = (update: () => void): void => update();

const setShimmerText = (element: HTMLElement, text: string, applyUpdate: (update: () => void) => void = applyDirectly): void => {
    const label = dom.resolve(`:scope > .${LABEL_CLASS}`, element);
    if (!(label instanceof HTMLElement)) throw new TypeError('Shimmer text requires its label');
    if (element.hasAttribute(PREVIOUS_TEXT_ATTRIBUTE)) {
        element.setAttribute(NEXT_TEXT_ATTRIBUTE, text);
        return;
    }
    const previous = label.textContent;
    const fades = previous !== '' && differsBeyondNumbers(previous, text) && element.isConnected && !isReducedAnimationScope(element);
    applyUpdate(() => {
        if (fades) {
            element.style.setProperty('--ui-shimmer-previous-size', `${String(element.offsetWidth)}px`);
            element.setAttribute(PREVIOUS_TEXT_ATTRIBUTE, previous);
        }
        syncTextContent(label, text);
        syncAttributeValue(element, 'data-text', text);
    });
    if (!fades) return;
    const settle = (): void => {
        const next = element.getAttribute(NEXT_TEXT_ATTRIBUTE);
        element.removeAttribute(PREVIOUS_TEXT_ATTRIBUTE);
        element.removeAttribute(NEXT_TEXT_ATTRIBUTE);
        if (next !== null) setShimmerText(element, next, applyUpdate);
    };
    const fade = label.getAnimations?.().find((animation) => animation instanceof CSSAnimation && animation.animationName === SHIMMER_TEXT_ENTER_ANIMATION);
    if (fade === undefined) {
        settle();
        return;
    }
    fade.addEventListener('finish', settle, { once: true });
    fade.addEventListener('cancel', settle, { once: true });
};

export { differsBeyondNumbers, renderShimmerText, setShimmerText, SHIMMER_TEXT_ENTER_ANIMATION };
