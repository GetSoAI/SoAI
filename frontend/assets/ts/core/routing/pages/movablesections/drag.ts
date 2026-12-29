/* SoAI - Shared routing drag [frontend/assets/ts/core/routing/pages/movablesections/drag.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { glideReorderTarget } from '@core/animations/reorderMotion.ts';
import { isRtl } from '@core/layout/direction.ts';
import { measureLayoutBox, measureLayoutPoint, measurePaintedTranslate, type GeometryBox, type GeometryPoint } from '@core/layout/elementGeometry.ts';
import { getWindow } from '@core/environment/public.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import type { GridPosition } from '@core/routing/pages/pagetypes/public.ts';
import { hideMovableDropIndicator, moveMovableDropIndicator, showMovableDropIndicator } from '@core/routing/pages/movablesections/dropIndicator.ts';
import { movableGridMetricsEqual } from '@core/routing/pages/movablesections/grid.ts';
import { captureMovableListSnapshot, previewMovableListTarget, resolveMovableListLayout, resolveMovableListTarget } from '@core/routing/pages/movablesections/listReorder.ts';
import { armMovableLongPress } from '@core/routing/pages/movablesections/longPress.ts';
import { resolveDraggedLayout } from '@core/routing/pages/movablesections/normalization.ts';
import { MOVABLE_LAYOUT_HIDE_SELECTOR } from '@core/routing/pages/movablesections/sectionVisibility.ts';
import type { MovableDragState, MovableGridMetrics, MovableListSnapshot, MovableSectionId, MovableSectionLayoutContext } from '@core/routing/pages/movablesections/types.ts';
import { getLayoutRuntimeManager } from '@core/runtime/LayoutManager.ts';
import { scheduleRequiredRender } from '@core/runtime/animationFrames.ts';
import type { GridAnimator } from '@core/ui/GridAnimator.ts';

const PRIMARY_POINTER_BUTTONS = 1;
const settlingSections = new WeakMap<HTMLElement, Animation>();

const handleMovableSectionDragMove = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, event: Event): void => {
    if (!(event instanceof PointerEvent)) return;
    const state = context.dragState;
    if (!state || event.pointerId !== state.pointerId) return;
    event.preventDefault();
    state.pointer = measureLayoutPoint(event, state.section);
    if ((event.buttons & PRIMARY_POINTER_BUTTONS) === 0) {
        releaseMovableSectionDrag(context);
        return;
    }
    if (!state.dragStarted) {
        if (Math.hypot(state.pointer.x - state.startX, state.pointer.y - state.startY) < context.config.settings.dragThreshold) return;
        beginMovableSectionDrag(context, state);
    }
    scheduleMovableSectionDragFrame(context);
};

const beginMovableSectionDrag = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, state: MovableDragState<TSectionId>): void => {
    state.dragStarted = true;
    state.section.classList.remove('is-pressed');
    state.section.classList.add('is-dragging');
    context.gridElement?.setAttribute('data-dragging', 'true');
    if (context.collapsed) state.list = captureMovableListSnapshot(context, state.source, state.id);
};

const scheduleMovableSectionDragFrame = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>): void => {
    const state = context.dragState;
    if (!state?.dragStarted || state.cancelFrame !== null) return;
    state.cancelFrame = scheduleRequiredRender((): void => {
        state.cancelFrame = null;
        if (context.dragState !== state) return;
        context.autoScroller?.update(state.pointer.y);
        updateDragLayout(context, state, true);
    });
};

const updateDragLayout = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, state: MovableDragState<TSectionId>, preview: boolean): void => {
    context.refreshMetrics();
    const metrics = context.metrics;
    const gridElement = context.gridElement;
    const animator = context.gridAnimator;
    if (!metrics || !gridElement || !animator) return;
    const gridBox = measureLayoutBox(gridElement);
    if (preview) glideReorderTarget(state.section, { x: state.restOffset.x + state.pointer.x - state.startX - (gridBox.left - state.gridOrigin.x), y: state.restOffset.y + state.pointer.y - state.startY - (gridBox.top - state.gridOrigin.y) }, undefined, false);
    if (context.collapsed) {
        if (state.list) updateListDragLayout(state, state.list, animator, gridBox, metrics);
        return;
    }
    const columns = context.getActiveColumns();
    const target = resolveDisplayGridPosition(state, columns, gridElement, gridBox, metrics);
    const previous = state.preview;
    if (previous && previous.x === target.x && previous.y === target.y && movableGridMetricsEqual(previous.metrics, metrics)) return;
    const previewLayout = resolveDraggedLayout(state.source, state.id, { ...target, ...state.span }, columns);
    state.preview = { ...target, metrics, layout: previewLayout };
    if (!preview) return;
    animator.animateToPreview(previewLayout, metrics);
    const landing = previewLayout.get(state.id);
    if (state.indicator && landing) moveMovableDropIndicator(state.indicator, landing, (element, position) => context.host.applyGridPosition(element, position));
};

const updateListDragLayout = <TSectionId extends MovableSectionId>(state: MovableDragState<TSectionId>, list: MovableListSnapshot<TSectionId>, animator: GridAnimator, gridBox: GeometryBox, metrics: MovableGridMetrics): void => {
    const dragged = list.slots[list.from];
    if (!dragged) return;
    const target = resolveMovableListTarget(list, state.pointer.y - state.grabOffsetY - gridBox.top + dragged.height / 2);
    if (state.preview && list.target === target) return;
    list.target = target;
    previewMovableListTarget(animator, list, target);
    state.preview = { x: 0, y: target, metrics, layout: resolveMovableListLayout(list, target, state.source) };
};

const resolveDisplayGridPosition = <TSectionId extends MovableSectionId>(state: MovableDragState<TSectionId>, activeColumns: number, gridElement: HTMLElement, gridBox: GeometryBox, metrics: MovableGridMetrics): { x: number; y: number } => {
    const rtl = isRtl(gridElement);
    const sectionInlineStart = rtl ? state.pointer.x + state.grabOffsetX : state.pointer.x - state.grabOffsetX;
    const offsetX = rtl ? gridBox.right - sectionInlineStart - metrics.paddingRight : sectionInlineStart - gridBox.left - metrics.paddingLeft;
    const offsetY = state.pointer.y - state.grabOffsetY - gridBox.top - metrics.paddingTop;
    const effectiveCellWidth = metrics.cellWidth + metrics.columnGap;
    const effectiveCellHeight = metrics.cellHeight + metrics.rowGap;
    if (effectiveCellWidth <= 0 || effectiveCellHeight <= 0) {
        throw new Error('Movable section grid metrics must be positive during drag');
    }
    const maxX = Math.max(0, activeColumns - state.span.width);
    return { x: clampNumber(Math.round(offsetX / effectiveCellWidth), 0, maxX), y: Math.max(0, Math.round(offsetY / effectiveCellHeight)) };
};

const handleMovableSectionDragRelease = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, event: Event): void => {
    if (!(event instanceof PointerEvent)) return;
    const state = context.dragState;
    if (!state || event.pointerId !== state.pointerId) return;
    event.preventDefault();
    state.pointer = measureLayoutPoint(event, state.section);
    releaseMovableSectionDrag(context);
};

const releaseMovableSectionDrag = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>): void => {
    const state = context.dragState;
    if (state?.dragStarted) {
        updateDragLayout(context, state, false);
        endMovableSectionDrag(context);
        return;
    }
    cancelMovableSectionDrag(context);
};

const trackMovableSectionSettling = (section: HTMLElement, animation: Animation): void => {
    section.classList.add('is-settling');
    settlingSections.set(section, animation);
    const settled = (): void => {
        if (settlingSections.get(section) !== animation) return;
        settlingSections.delete(section);
        section.classList.remove('is-settling');
    };
    animation.addEventListener('finish', settled, { once: true });
    animation.addEventListener('cancel', settled, { once: true });
};

const liftMovableSection = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, section: HTMLElement): void => {
    section.classList.add('is-pressed');
    context.host.updateStyle(section, 'scale', String(context.config.settings.dragScale));
};

const settleMovableSectionLift = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, section: HTMLElement): void => {
    section.classList.remove('is-pressed');
    context.host.updateStyle(section, 'scale', '');
    const settling = section.getAnimations().find((animation) => animation instanceof CSSTransition && animation.transitionProperty === 'scale' && animation.playState === 'running');
    if (settling) trackMovableSectionSettling(section, settling);
};

const settleMovableSectionDrag = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, commit: () => void): void => {
    const state = context.dragState;
    if (!state) return;
    const glides = context.gridAnimator?.settleLayout(commit) ?? null;
    if (glides === null) commit();
    const glide = glides?.get(state.section);
    cleanupMovableSectionDrag(context);
    if (glide) trackMovableSectionSettling(state.section, glide);
};

const cancelMovableSectionDrag = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>): void => {
    settleMovableSectionDrag(context, () => context.applyLayout(context.getDisplayLayout()));
};

const endMovableSectionDrag = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>): void => {
    const state = context.dragState;
    if (!state) return;
    const preview = state.preview;
    settleMovableSectionDrag(context, () => {
        if (preview) context.commitDisplayLayout(preview.layout);
        else context.applyLayout(context.getDisplayLayout());
    });
};

const startMovableSectionPointerSession = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, section: HTMLElement, id: TSectionId, handle: HTMLElement, pointerId: number, point: GeometryPoint): void => {
    const sectionBounds = measureLayoutBox(section);
    const gridBounds = context.gridElement ? measureLayoutBox(context.gridElement) : sectionBounds;
    const source = context.getDisplayLayout();
    const displayPosition = source.get(id);
    if (!sectionBounds.width || !sectionBounds.height || !displayPosition) {
        return;
    }
    const restOffset = measurePaintedTranslate(section);
    glideReorderTarget(section, restOffset, undefined, false);
    context.dragState = {
        id,
        pointerId,
        section,
        handle,
        origin: { ...displayPosition },
        source,
        list: null,
        startX: point.x,
        startY: point.y,
        pointer: point,
        restOffset,
        dragStarted: false,
        grabOffsetX: isRtl(section) ? sectionBounds.right - point.x : point.x - sectionBounds.left,
        grabOffsetY: point.y - sectionBounds.top,
        gridOrigin: { x: gridBounds.left, y: gridBounds.top },
        span: { width: Math.max(1, displayPosition.width), height: Math.max(1, displayPosition.height) },
        preview: null,
        indicator: null,
        cancelFrame: null,
        disposers: []
    };
    context.suppressNextClick = true;
    context.editMotion.pause(section);
    liftMovableSection(context, section);
    if (context.gridElement && !context.collapsed) context.dragState.indicator = showMovableDropIndicator(context.gridElement, displayPosition, (element, position) => context.host.applyGridPosition(element, position));
    context.gridAnimator?.capturePositions(id, new Map<string, GridPosition>(source));
    capturePointer(context, handle, pointerId);
    getLayoutRuntimeManager().setBodyStyle('userSelect', 'none');
    const windowTarget = getWindow();
    context.dragState.disposers.push(
        context.host.on(windowTarget, 'pointermove', (dragEvent: Event): void => handleMovableSectionDragMove(context, dragEvent)),
        context.host.on(windowTarget, 'pointerup', (dragEvent: Event): void => handleMovableSectionDragRelease(context, dragEvent)),
        context.host.on(windowTarget, 'pointercancel', (cancelEvent): void => {
            if (cancelEvent instanceof PointerEvent && cancelEvent.pointerId === pointerId) cancelMovableSectionDrag(context);
        }),
        context.host.on(windowTarget, 'scroll', (): void => scheduleMovableSectionDragFrame(context), { capture: true, passive: true }),
        context.host.on(handle, 'lostpointercapture', (lostEvent): void => {
            if (lostEvent instanceof PointerEvent && lostEvent.pointerId === pointerId && lostEvent.target === handle) releaseMovableSectionDrag(context);
        })
    );
};

const registerMovableSectionDrag = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, section: HTMLElement, id: TSectionId): void => {
    const handle = context.host.optionalHTMLElement(context.config.dragHandleSelector, section);
    if (!handle) {
        return;
    }
    const onPointerDown = (event: Event): void => {
        if (!(event instanceof PointerEvent) || !event.isPrimary || event.button !== 0 || context.dragState !== null) return;
        const target = event.target;
        if (target instanceof Element && target.closest(`${context.config.invalidDragSelector}, ${MOVABLE_LAYOUT_HIDE_SELECTOR}`)) return;
        if (!context.locked) {
            startMovableSectionPointerSession(context, section, id, handle, event.pointerId, measureLayoutPoint(event, section));
            return;
        }
        if (context.longPressHandler?.isAvailable()) {
            let raised = false;
            armMovableLongPress(context, section, event, {
                raise: (): void => {
                    raised = true;
                    liftMovableSection(context, section);
                },
                end: (): void => {
                    if (raised) settleMovableSectionLift(context, section);
                },
                fire: (point: GeometryPoint): void => {
                    if (!context.locked && context.dragState === null && section.isConnected) startMovableSectionPointerSession(context, section, id, handle, event.pointerId, point);
                    if (context.dragState?.section !== section) settleMovableSectionLift(context, section);
                }
            });
        }
    };
    const onTouchMove = (event: Event): void => {
        if (context.dragState !== null && event.cancelable) event.preventDefault();
    };
    const onContextMenu = (event: Event): void => {
        if (context.longPressCancel !== null || context.dragState !== null || !context.locked) event.preventDefault();
    };
    context.sectionDisposers.push(context.host.on(handle, 'pointerdown', onPointerDown));
    context.sectionDisposers.push(context.host.on(handle, 'touchmove', onTouchMove, { passive: false }));
    context.sectionDisposers.push(context.host.on(handle, 'contextmenu', onContextMenu));
};

const logMovableDragFailure = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, failure: Error): void => {
    context.host.logger('debug', context.config.logLabel, { name: failure.name, message: failure.message });
};

const capturePointer = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, handle: HTMLElement, pointerId: number): void => {
    if (!('setPointerCapture' in handle && typeof handle.setPointerCapture === 'function')) return;
    try {
        handle.setPointerCapture(pointerId);
    } catch (error) {
        logMovableDragFailure(context, ensureError(error));
    }
};

const cleanupMovableSectionDrag = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>): void => {
    const state = context.dragState;
    if (!state) return;
    context.dragState = null;
    state.cancelFrame?.();
    state.cancelFrame = null;
    for (const dispose of state.disposers) {
        try {
            dispose();
        } catch (error) {
            logMovableDragFailure(context, ensureError(error));
        }
    }
    try {
        state.handle.releasePointerCapture(state.pointerId);
    } catch (error) {
        logMovableDragFailure(context, ensureError(error));
    }
    if (state.indicator) hideMovableDropIndicator(state.indicator);
    state.section.classList.remove('is-dragging');
    if (!state.dragStarted) settleMovableSectionLift(context, state.section);
    else context.host.updateStyle(state.section, 'scale', '');
    if (!context.locked) context.editMotion.resume(state.section);
    context.gridAnimator?.clearSnapshot();
    context.gridElement?.removeAttribute('data-dragging');
    getLayoutRuntimeManager().clearBodyStyle('userSelect');
};

export { cancelMovableSectionDrag, registerMovableSectionDrag };
