/* SoAI - Shared modals modalhost validation [frontend/assets/ts/core/modals/modalhost/guards.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import type { ClientPoint } from '@core/modals/modalhost/types.ts';
import { measureLayoutPoint, measureLayoutTouchPoint } from '@core/layout/elementGeometry.ts';

const getClientPoint = (event: Event, scope: Document | Element): ClientPoint | null => {
    if (event instanceof MouseEvent || event instanceof PointerEvent) {
        const point = measureLayoutPoint(event, scope);
        const clientX = point.x;
        const clientY = point.y;
        if (Number.isFinite(clientX) && Number.isFinite(clientY)) {
            return { clientX, clientY, isTouch: false };
        }
        return null;
    }
    const touchCtor: typeof TouchEvent | null = typeof TouchEvent === 'function' ? TouchEvent : null;
    if (touchCtor && event instanceof touchCtor) {
        const first = event.touches[0] ?? null;
        if (!first) {
            return null;
        }
        const point = measureLayoutTouchPoint(first, scope);
        const clientX = point.x;
        const clientY = point.y;
        if (Number.isFinite(clientX) && Number.isFinite(clientY)) {
            return { clientX, clientY, isTouch: true };
        }
    }
    return null;
};

const resolveModalGestureTarget = (target: EventTarget | null, handleSelector: string): { handle: HTMLElement; modal: HTMLElement; content: HTMLElement } | null => {
    const targetElement = target instanceof Element ? target : null;
    const handle = targetElement?.closest?.(handleSelector);
    if (!(handle instanceof HTMLElement)) return null;
    const modal = handle.closest('.ui-modal');
    if (!(modal instanceof HTMLElement)) return null;
    const content = dom.resolve('.modal-content', modal);
    return content instanceof HTMLElement ? { handle, modal, content } : null;
};

const resolveClosestModalId = (element: Element | null): string | null => {
    const modal = element?.closest?.('.ui-modal');
    if (!(modal instanceof HTMLElement)) {
        return null;
    }
    const id = modal.id;
    return id ? id : null;
};

const resolveModalCloseTrigger = (target: Element | null): Element | null => target?.closest('[data-modal-close]') ?? null;

export { getClientPoint, resolveClosestModalId, resolveModalCloseTrigger, resolveModalGestureTarget };
