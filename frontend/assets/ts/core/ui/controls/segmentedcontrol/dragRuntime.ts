/* SoAI - Delegated segmented control pointer dragging [frontend/assets/ts/core/ui/controls/segmentedcontrol/dragRuntime.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isRtl } from '@core/layout/direction.ts';
import { measureViewportPoint } from '@core/layout/elementGeometry.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { bindDragLifecycle, createDragClickSuppression, resolveHorizontalDragIntent } from '@core/ui/controls/dragGesture.ts';
import { segmentedOptions } from '@core/ui/controls/segmentedcontrol/view.ts';

const SEGMENT_INDEX_PROPERTY = '--ui-segmented-index';

interface SegmentDrag {
    control: HTMLElement;
    pointerId: number;
    startX: number;
    startY: number;
    startIndex: number;
    count: number;
    track: number;
    direction: number;
    progress: number;
    dragging: boolean;
}

const isAvailable = (control: HTMLElement, startIndex: number): boolean => control.isConnected && !control.closest('[inert]') && control.dataset['segmentedIndex'] === String(startIndex);

const createSegmentedControlDragRuntime = (documentRef: Document) => {
    let cleanup: (() => void) | null = null;
    let active: SegmentDrag | null = null;
    const suppression = createDragClickSuppression();

    const release = (control: HTMLElement): void => {
        delete control.dataset['segmentedDragging'];
        control.style.removeProperty(SEGMENT_INDEX_PROPERTY);
    };

    const dropOption = (gesture: SegmentDrag): HTMLButtonElement | null => {
        const index = clampNumber(Math.round(gesture.progress), 0, gesture.count - 1);
        if (index === gesture.startIndex) return null;
        const option = segmentedOptions(gesture.control)[index];
        return option !== undefined && !option.disabled ? option : null;
    };

    const finish = (commit: boolean): void => {
        const gesture = active;
        active = null;
        if (!gesture) return;
        const { control, pointerId, dragging } = gesture;
        if (control.hasPointerCapture?.(pointerId)) control.releasePointerCapture(pointerId);
        if (!dragging) return;
        suppression.suppress(control);
        const drop = commit && isAvailable(control, gesture.startIndex) ? dropOption(gesture) : null;
        drop?.click();
        release(control);
    };

    const cancel = (): void => finish(false);

    const pointerDown = (event: Event): void => {
        if (!(event instanceof PointerEvent) || event.button !== 0 || !event.isPrimary) return;
        if (active) {
            cancel();
            return;
        }
        suppression.clear();
        const option = event.target instanceof Element ? event.target.closest('.ui-segmented-control__option') : null;
        const control = option?.closest('.ui-segmented-control');
        if (!(option instanceof HTMLButtonElement) || !(control instanceof HTMLElement) || option.disabled) return;
        const count = segmentedOptions(control).length;
        const startIndex = Number(control.dataset['segmentedIndex']);
        if (count < 2 || !Number.isInteger(startIndex) || !isAvailable(control, startIndex) || control.clientWidth <= 0) return;
        const position = measureViewportPoint(event);
        active = {
            control,
            pointerId: event.pointerId,
            startX: position.x,
            startY: position.y,
            startIndex,
            count,
            track: control.clientWidth / count,
            direction: isRtl(control) ? -1 : 1,
            progress: startIndex,
            dragging: false
        };
    };

    const pointerMove = (event: Event): void => {
        const gesture = active;
        if (!(event instanceof PointerEvent) || !gesture || event.pointerId !== gesture.pointerId) return;
        if (!isAvailable(gesture.control, gesture.startIndex)) {
            cancel();
            return;
        }
        const position = measureViewportPoint(event);
        const horizontal = position.x - gesture.startX;
        const vertical = position.y - gesture.startY;
        if (!gesture.dragging) {
            const intent = resolveHorizontalDragIntent(horizontal, vertical);
            if (intent === 'pending') return;
            if (intent === 'vertical') {
                cancel();
                return;
            }
            gesture.dragging = true;
            gesture.control.dataset['segmentedDragging'] = 'true';
            gesture.control.setPointerCapture?.(gesture.pointerId);
        }
        event.preventDefault();
        gesture.progress = clampNumber(gesture.startIndex + (horizontal * gesture.direction) / gesture.track, 0, gesture.count - 1);
        gesture.control.style.setProperty(SEGMENT_INDEX_PROPERTY, String(gesture.progress));
    };

    return {
        initialize(): void {
            if (cleanup) return;
            cleanup = bindDragLifecycle(documentRef, { pointerDown, pointerMove, active: () => (active ? { pointerId: active.pointerId, dragging: active.dragging, captureTarget: active.control } : null), finish, cancel, suppression });
        },
        destroy(): void {
            const unbind = cleanup;
            cleanup = null;
            unbind?.();
        }
    };
};

export { createSegmentedControlDragRuntime };
