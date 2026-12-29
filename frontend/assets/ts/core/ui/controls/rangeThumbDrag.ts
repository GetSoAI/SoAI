/* SoAI - Continuous thumb positioning for native range inputs [frontend/assets/ts/core/ui/controls/rangeThumbDrag.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parsePositiveCssPixelValue } from '@core/dom/attributes.ts';
import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { measureElementBorderBoxDimensions, measureViewportBox, measureViewportPoint } from '@core/layout/elementGeometry.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';

const OFFSET_PROPERTY = '--range-thumb-offset';
const DRAGGING_ATTRIBUTE = 'data-range-dragging';

interface RangeThumbDrag {
    input: HTMLInputElement;
    pointerId: number;
    pointerX: number;
    grabOffset: number;
}

const isAvailable = (input: HTMLInputElement): boolean => input.isConnected && input.type === 'range' && !input.matches(':disabled') && !input.closest('[inert], [aria-disabled="true"]');

const measureThumb = (input: HTMLInputElement, style: CSSStyleDeclaration) => {
    const minimum = Number(input.min || '0');
    const maximum = Number(input.max || '100');
    const value = input.valueAsNumber;
    const bounds = measureViewportBox(input);
    const thumbSize = parsePositiveCssPixelValue(style.getPropertyValue('--range-thumb-size'), 0);
    const leftInset = parsePositiveCssPixelValue(style.paddingLeft, 0) + parsePositiveCssPixelValue(style.borderLeftWidth, 0);
    const rightInset = parsePositiveCssPixelValue(style.paddingRight, 0) + parsePositiveCssPixelValue(style.borderRightWidth, 0);
    const borderBoxWidth = measureElementBorderBoxDimensions(input, style).width;
    const travel = borderBoxWidth - leftInset - rightInset - thumbSize;
    if (!(maximum > minimum && Number.isFinite(value) && bounds.width > 0 && thumbSize > 0 && travel > 0)) return null;

    const scale = bounds.width / borderBoxWidth;
    const halfThumb = (thumbSize * scale) / 2;
    const left = bounds.left + leftInset * scale + halfThumb;
    const right = left + travel * scale;
    const progress = (value - minimum) / (maximum - minimum);
    const rtl = style.direction === 'rtl';
    const center = left + (rtl ? 1 - progress : progress) * (right - left);
    return { left, right, center, halfThumb, inlineScale: rtl ? -scale : scale };
};

const bindRangeThumbDrag = (documentRef: Document): (() => void) => {
    const view = documentRef.defaultView;
    if (!view) throw new Error('Range thumb dragging requires an owning window');
    let active: RangeThumbDrag | null = null;
    let frame: number | null = null;

    const finish = (): void => {
        if (frame !== null) view.cancelAnimationFrame(frame);
        frame = null;
        if (!active) return;
        const { input } = active;
        active = null;
        input.removeAttribute(DRAGGING_ATTRIBUTE);
        input.style.removeProperty(OFFSET_PROPERTY);
    };

    const render = (): void => {
        frame = null;
        if (!active) return;
        const { input, pointerX, grabOffset } = active;
        const geometry = isAvailable(input) ? measureThumb(input, getComputedStyleStrict(input)) : null;
        if (!geometry) {
            finish();
            return;
        }
        const center = clampNumber(pointerX - grabOffset, geometry.left, geometry.right);
        input.style.setProperty(OFFSET_PROPERTY, String((center - geometry.center) / geometry.inlineScale));
    };

    const pointerDown = (event: Event): void => {
        if (!(event instanceof PointerEvent) || !event.isPrimary || event.button !== 0) return;
        finish();
        const input = event.target;
        if (!(input instanceof HTMLInputElement) || !isAvailable(input)) return;
        const style = getComputedStyleStrict(input);
        const geometry = measureThumb(input, style);
        if (!geometry) return;
        const paintedOffset = Number.parseFloat(style.getPropertyValue(OFFSET_PROPERTY)) || 0;
        const pointerX = measureViewportPoint(event).x;
        const distanceFromThumb = pointerX - geometry.center - paintedOffset * geometry.inlineScale;
        const grabbedThumb = Math.abs(distanceFromThumb) <= geometry.halfThumb;
        active = { input, pointerId: event.pointerId, pointerX, grabOffset: grabbedThumb ? distanceFromThumb : 0 };
        input.setAttribute(DRAGGING_ATTRIBUTE, '');
        if (grabbedThumb && paintedOffset) input.style.setProperty(OFFSET_PROPERTY, String(paintedOffset));
        frame = view.requestAnimationFrame(render);
    };

    const pointerMove = (event: Event): void => {
        if (!(event instanceof PointerEvent) || !active || event.pointerId !== active.pointerId) return;
        if ((event.buttons & 1) === 0) {
            finish();
            return;
        }
        const pointerX = measureViewportPoint(event).x;
        if (pointerX === active.pointerX) return;
        active.pointerX = pointerX;
        frame ??= view.requestAnimationFrame(render);
    };

    const endPointer = (event: Event): void => {
        if (event instanceof PointerEvent && event.pointerId === active?.pointerId) finish();
    };
    const keyDown = (event: Event): void => {
        if (event instanceof KeyboardEvent && (event.key === 'Escape' || event.target === active?.input)) finish();
    };

    const unbind = bindEventGroup([{ target: documentRef, type: 'pointerdown', listener: pointerDown, options: true }, { target: documentRef, type: 'pointermove', listener: pointerMove, options: { capture: true, passive: true } }, ...['pointerup', 'pointercancel', 'lostpointercapture'].map((type) => ({ target: documentRef, type, listener: endPointer, options: true })), { target: documentRef, type: 'keydown', listener: keyDown, options: true }, { target: documentRef, type: 'visibilitychange', listener: finish }, ...['blur', 'pagehide'].map((type) => ({ target: view, type, listener: finish }))]);

    return (): void => {
        unbind();
        finish();
    };
};

export { bindRangeThumbDrag };
