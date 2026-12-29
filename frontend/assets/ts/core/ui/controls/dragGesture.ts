/* SoAI - Shared pointer drag lifecycle for delegated controls [frontend/assets/ts/core/ui/controls/dragGesture.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';

const DRAG_CLICK_SUPPRESSION_MS = 1000;
const DRAG_THRESHOLD_PX = 4;

const resolveHorizontalDragIntent = (horizontal: number, vertical: number): 'pending' | 'vertical' | 'horizontal' => {
    const horizontalDistance = Math.abs(horizontal);
    const verticalDistance = Math.abs(vertical);
    if (Math.max(horizontalDistance, verticalDistance) < DRAG_THRESHOLD_PX) return 'pending';
    return verticalDistance > horizontalDistance ? 'vertical' : 'horizontal';
};

interface DragClickSuppression {
    readonly clear: () => void;
    readonly suppress: (scope: HTMLElement) => void;
    readonly absorb: (event: Event) => void;
}

const createDragClickSuppression = (): DragClickSuppression => {
    let scope: HTMLElement | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const clear = (): void => {
        if (timer !== null) clearTimeout(timer);
        timer = null;
        scope = null;
    };
    return {
        clear,
        suppress(next: HTMLElement): void {
            clear();
            scope = next;
            timer = setTimeout(clear, DRAG_CLICK_SUPPRESSION_MS);
        },
        absorb(event: Event): void {
            if (!(event instanceof MouseEvent) || event.detail === 0 || !scope || !(event.target instanceof Node) || !scope.contains(event.target)) return;
            event.preventDefault();
            event.stopImmediatePropagation();
        }
    };
};

interface DragLifecycleHandlers {
    readonly pointerDown: (event: Event) => void;
    readonly pointerMove: (event: Event) => void;
    readonly active: () => { pointerId: number; dragging: boolean; captureTarget: HTMLElement } | null;
    readonly finish: (commit: boolean) => void;
    readonly cancel: () => void;
    readonly suppression: DragClickSuppression;
}

const bindDragLifecycle = (documentRef: Document, handlers: DragLifecycleHandlers): (() => void) => {
    const view = documentRef.defaultView;
    if (!view) throw new Error('Drag gestures require an owning window');
    const keyDown = (event: Event): void => {
        if (event instanceof KeyboardEvent && event.key === 'Escape') handlers.cancel();
    };
    const visibility = (): void => {
        if (documentRef.hidden) handlers.cancel();
    };
    const pointerUp = (event: Event): void => {
        if (!(event instanceof PointerEvent) || event.pointerId !== handlers.active()?.pointerId) return;
        handlers.pointerMove(event);
        if (handlers.active()?.dragging) event.preventDefault();
        handlers.finish(true);
    };
    const pointerCancel = (event: Event): void => {
        const active = handlers.active();
        if (!(event instanceof PointerEvent) || event.pointerId !== active?.pointerId) return;
        if (event.type === 'lostpointercapture' && event.target !== active.captureTarget) return;
        handlers.cancel();
    };
    const unbind = bindEventGroup([
        { target: documentRef, type: 'pointerdown', listener: handlers.pointerDown, options: true },
        { target: documentRef, type: 'pointermove', listener: handlers.pointerMove, options: { capture: true, passive: false } },
        { target: documentRef, type: 'pointerup', listener: pointerUp, options: true },
        { target: documentRef, type: 'pointercancel', listener: pointerCancel, options: true },
        { target: documentRef, type: 'lostpointercapture', listener: pointerCancel, options: true },
        { target: documentRef, type: 'click', listener: handlers.suppression.absorb, options: true },
        { target: documentRef, type: 'keydown', listener: keyDown, options: true },
        { target: documentRef, type: 'visibilitychange', listener: visibility },
        { target: view, type: 'blur', listener: handlers.cancel },
        { target: view, type: 'pagehide', listener: handlers.cancel }
    ]);
    return (): void => {
        try {
            handlers.cancel();
        } finally {
            unbind();
            handlers.suppression.clear();
        }
    };
};

export { bindDragLifecycle, createDragClickSuppression, resolveHorizontalDragIntent };
