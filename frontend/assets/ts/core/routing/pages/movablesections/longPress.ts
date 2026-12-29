/* SoAI - Shared routing movable section header long-press arming [frontend/assets/ts/core/routing/pages/movablesections/longPress.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getWindow } from '@core/environment/public.ts';
import { measureLayoutPoint, type GeometryPoint } from '@core/layout/elementGeometry.ts';
import type { MovableSectionId, MovableSectionLayoutContext } from '@core/routing/pages/movablesections/types.ts';

const MOVABLE_LONG_PRESS_RAISE_DELAY_MS = 500;
const MOVABLE_LONG_PRESS_ACTIVATION_DELAY_MS = 900;
const MOVABLE_LONG_PRESS_TOLERANCE_PX = 10;

interface MovableLongPressGesture {
    raise: () => void;
    end: () => void;
    fire: (point: GeometryPoint) => void;
}

const armMovableLongPress = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, section: HTMLElement, event: PointerEvent, gesture: MovableLongPressGesture): void => {
    context.longPressCancel?.();
    const start = measureLayoutPoint(event, section);
    let point = start;
    let timerId: number | null = null;
    const disposers: Array<() => void> = [];
    const disarm = (): boolean => {
        if (context.longPressCancel !== cancel) return false;
        context.longPressCancel = null;
        context.host.clearTimer(timerId);
        timerId = null;
        for (const dispose of disposers.splice(0)) dispose();
        return true;
    };
    const cancel = (): void => {
        if (disarm()) gesture.end();
    };
    const isSessionPointer = (candidate: Event): candidate is PointerEvent => candidate instanceof PointerEvent && candidate.pointerId === event.pointerId;
    context.longPressCancel = cancel;
    const windowTarget = getWindow();
    disposers.push(
        context.host.on(windowTarget, 'pointermove', (moveEvent: Event): void => {
            if (!isSessionPointer(moveEvent)) return;
            point = measureLayoutPoint(moveEvent, section);
            if ((moveEvent.buttons & event.buttons) === 0 || Math.hypot(point.x - start.x, point.y - start.y) > MOVABLE_LONG_PRESS_TOLERANCE_PX) cancel();
        }),
        context.host.on(windowTarget, 'pointerup', (upEvent: Event): void => {
            if (isSessionPointer(upEvent)) cancel();
        }),
        context.host.on(windowTarget, 'pointercancel', (cancelEvent: Event): void => {
            if (isSessionPointer(cancelEvent)) cancel();
        }),
        context.host.on(windowTarget, 'blur', cancel),
        context.host.on(windowTarget, 'pointerdown', (downEvent: Event): void => {
            if (downEvent instanceof PointerEvent && downEvent.pointerId !== event.pointerId) cancel();
        }),
        context.host.on(
            windowTarget,
            'scroll',
            (scrollEvent: Event): void => {
                if (scrollEvent.target instanceof Node && scrollEvent.target.contains(section)) cancel();
            },
            { capture: true, passive: true }
        )
    );
    const fire = (): void => {
        timerId = null;
        if (!disarm()) return;
        if (context.longPressHandler?.enter() !== true) {
            gesture.end();
            return;
        }
        context.suppressNextClick = true;
        gesture.fire(point);
    };
    timerId = context.host.setTimer((): void => {
        timerId = null;
        if (context.longPressHandler?.isAvailable() !== true) {
            cancel();
            return;
        }
        gesture.raise();
        timerId = context.host.setTimer(fire, MOVABLE_LONG_PRESS_ACTIVATION_DELAY_MS - MOVABLE_LONG_PRESS_RAISE_DELAY_MS);
    }, MOVABLE_LONG_PRESS_RAISE_DELAY_MS);
};

export { armMovableLongPress, MOVABLE_LONG_PRESS_ACTIVATION_DELAY_MS, MOVABLE_LONG_PRESS_RAISE_DELAY_MS, MOVABLE_LONG_PRESS_TOLERANCE_PX };
