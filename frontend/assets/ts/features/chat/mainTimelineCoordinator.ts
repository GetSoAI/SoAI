/* SoAI - Shared main timeline observation and animation-frame coordination [frontend/assets/ts/features/chat/mainTimelineCoordinator.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createAbortError } from '@core/errors/abort.ts';
import { dom } from '@core/dom/dom.ts';
import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { createWheelScrollHandoff } from '@core/dom/wheelScrollHandoff.ts';
import { isPresentationOwnerCurrent, isPresentationOwnerFocused } from '@core/presentationOwner.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { animateElementScroll } from '@core/animations/scrollMotion.ts';
import { beginMainTimelineProgrammaticScroll, isMainTimelineKeyboardScrollForArea, measureMainTimelineScroll, type MainTimelineScrollMeasurement } from '@features/chat/mainTimelineScroll.ts';

type TimelineFrameWrite = () => void;
type TimelineFrameMeasure = (readScroll: () => MainTimelineScrollMeasurement, readScrollTop: () => number) => TimelineFrameWrite | null;
type TimelineResizeListener = (entries: readonly ResizeObserverEntry[]) => void;
type TimelineMutationListener = (records: readonly MutationRecord[]) => void;
type NativeGesturePhase = 'idle' | 'touching' | 'settling';

type MainTimelineCoordinator = {
    beginProgrammaticScroll: () => () => void;
    scrollTo: (top: number, signal: AbortSignal) => Promise<void>;
    scheduleFrame: (key: string, measure: TimelineFrameMeasure) => void;
    cancelFrame: (key: string) => void;
    observeResize: (element: Element) => () => void;
    subscribeResize: (listener: TimelineResizeListener) => () => void;
    subscribeMutations: (listener: TimelineMutationListener) => () => void;
    subscribeNativeGestureSettled: (listener: () => void) => () => void;
    getCachedElementHeight: (element: Element) => number | null;
    isNativeGestureActive: () => boolean;
    release: () => void;
};

type MainTimelineCoordinatorState = {
    coordinator: MainTimelineCoordinator;
    owner: PresentationOwner;
    messagesRoot: HTMLElement;
    isScrolling: () => boolean;
    retain: () => void;
};

const NATIVE_GESTURE_SETTLE_DELAY_MS = 100;
const coordinatorByArea = new WeakMap<HTMLElement, MainTimelineCoordinatorState>();
const isMainTimelineScrollInProgress = (messagesArea: HTMLElement): boolean => coordinatorByArea.get(messagesArea)?.isScrolling() ?? false;

const syncTranscriptStatus = (messagesArea: HTMLElement, messagesRoot: HTMLElement): void => {
    const status = dom.resolve(':scope > .chat-page-empty-state', messagesRoot);
    syncAttributeValue(messagesArea, 'data-transcript-status', status ? (status.getAttribute('data-state') ?? 'empty') : null);
};

const createMainTimelineCoordinatorState = (messagesArea: HTMLElement, messagesRoot: HTMLElement, windowRef: Window & typeof globalThis, owner: PresentationOwner): MainTimelineCoordinatorState => {
    const resizeListeners = new Set<TimelineResizeListener>();
    const mutationListeners = new Set<TimelineMutationListener>();
    const nativeGestureSettledListeners = new Set<() => void>();
    const resizeObservationCounts = new Map<Element, number>();
    const cachedHeightByElement = new WeakMap<Element, number>();
    const pendingFrameMeasures = new Map<string, TimelineFrameMeasure>();
    let referenceCount = 0;
    let frameId: number | null = null;
    let nativeGestureSettleTimerId: number | null = null;
    let nativeGesturePhase: NativeGesturePhase = 'idle';
    let scrollSettlesAt = 0;
    let disposed = false;

    const ResizeObserverCtor = windowRef.ResizeObserver;
    const MutationObserverCtor = windowRef.MutationObserver;
    const TouchEventCtor = windowRef.TouchEvent;
    const resizeObserver = new ResizeObserverCtor((entries: ResizeObserverEntry[]) => {
        for (const entry of entries) {
            cachedHeightByElement.set(entry.target, entry.contentRect.height);
        }
        for (const listener of resizeListeners) {
            listener(entries);
        }
    });
    const mutationObserver = new MutationObserverCtor((records: MutationRecord[]) => {
        if (records.some((record) => record.type === 'childList' && record.target === messagesRoot)) syncTranscriptStatus(messagesArea, messagesRoot);
        for (const listener of mutationListeners) {
            listener(records);
        }
    });

    syncTranscriptStatus(messagesArea, messagesRoot);
    mutationObserver.observe(messagesRoot, {
        attributeFilter: ['class', 'data-id', 'data-collapsed', 'data-collapsing', 'data-stream-segment-key', 'style'],
        attributeOldValue: true,
        attributes: true,
        characterData: true,
        childList: true,
        subtree: true
    });
    mutationObserver.observe(messagesArea, {
        attributeFilter: ['class', 'style'],
        attributes: true
    });

    const flushFrame = (): void => {
        frameId = null;
        if (disposed) {
            return;
        }
        const measures = Array.from(pendingFrameMeasures.values());
        pendingFrameMeasures.clear();
        const writes: TimelineFrameWrite[] = [];
        let scroll: MainTimelineScrollMeasurement | null = null;
        let scrollTop: number | undefined;
        const readScrollTop = (): number => (scrollTop ??= messagesArea.scrollTop);
        const readScroll = (): MainTimelineScrollMeasurement => (scroll ??= measureMainTimelineScroll(messagesArea, readScrollTop()));
        for (const measure of measures) {
            const write = measure(readScroll, readScrollTop);
            if (write) {
                writes.push(write);
            }
        }
        for (const write of writes) {
            write();
        }
        if (pendingFrameMeasures.size > 0 && frameId === null) {
            frameId = windowRef.requestAnimationFrame(flushFrame);
        }
    };

    const scheduleFrame = (key: string, measure: TimelineFrameMeasure): void => {
        if (disposed) {
            return;
        }
        if (key.trim().length === 0) {
            throw new Error('Main timeline frame keys must not be empty');
        }
        pendingFrameMeasures.set(key, measure);
        if (frameId === null) {
            frameId = windowRef.requestAnimationFrame(flushFrame);
        }
    };
    const cancelFrame = (key: string): void => {
        pendingFrameMeasures.delete(key);
        if (pendingFrameMeasures.size === 0 && frameId !== null) {
            windowRef.cancelAnimationFrame(frameId);
            frameId = null;
        }
    };

    const observeResize = (element: Element): (() => void) => {
        if (disposed) {
            throw new Error('Cannot observe a disposed main timeline coordinator');
        }
        const nextCount = (resizeObservationCounts.get(element) ?? 0) + 1;
        resizeObservationCounts.set(element, nextCount);
        if (nextCount === 1) {
            resizeObserver.observe(element);
        }
        let observing = true;
        return () => {
            if (!observing || disposed) {
                return;
            }
            observing = false;
            const currentCount = resizeObservationCounts.get(element) ?? 0;
            if (currentCount <= 1) {
                resizeObservationCounts.delete(element);
                resizeObserver.unobserve(element);
                return;
            }
            resizeObservationCounts.set(element, currentCount - 1);
        };
    };

    const scheduleNativeGestureSettled = (): void => {
        if (nativeGestureSettleTimerId !== null) {
            windowRef.clearTimeout(nativeGestureSettleTimerId);
        }
        nativeGestureSettleTimerId = windowRef.setTimeout(() => {
            nativeGestureSettleTimerId = null;
            nativeGesturePhase = 'idle';
            for (const listener of nativeGestureSettledListeners) {
                listener();
            }
        }, NATIVE_GESTURE_SETTLE_DELAY_MS);
    };
    const handleTouchStart = (): void => {
        nativeGesturePhase = 'touching';
        if (nativeGestureSettleTimerId !== null) {
            windowRef.clearTimeout(nativeGestureSettleTimerId);
            nativeGestureSettleTimerId = null;
        }
    };
    const handleTouchEnd = (event: Event): void => {
        if (typeof TouchEventCtor === 'function' && event instanceof TouchEventCtor && Array.from(event.touches).some((contact) => contact.target instanceof windowRef.Node && messagesArea.contains(contact.target))) return;
        nativeGesturePhase = 'settling';
        scheduleNativeGestureSettled();
    };
    const handleScroll = (): void => {
        scrollSettlesAt = windowRef.performance.now() + NATIVE_GESTURE_SETTLE_DELAY_MS;
        if (nativeGesturePhase === 'settling') {
            scheduleNativeGestureSettled();
        }
    };
    const markScrollGesture = (): void => {
        if (nativeGesturePhase === 'touching') return;
        nativeGesturePhase = 'settling';
        scheduleNativeGestureSettled();
    };
    const wheelScrollHandoff = createWheelScrollHandoff(messagesArea, windowRef);
    const handleWheel = (event: WheelEvent): void => {
        markScrollGesture();
        wheelScrollHandoff.handleWheel(event);
    };
    const handleKeyboardScroll = (event: Event): void => {
        if (isPresentationOwnerFocused(owner) && isAvailableFocusTarget(messagesArea) && isMainTimelineKeyboardScrollForArea(event, messagesArea)) markScrollGesture();
    };
    messagesArea.ownerDocument.addEventListener('keydown', handleKeyboardScroll, { passive: true });
    messagesArea.addEventListener('wheel', handleWheel, { passive: true });
    messagesArea.addEventListener('touchstart', handleTouchStart, { passive: true });
    messagesArea.addEventListener('touchend', handleTouchEnd, { passive: true });
    messagesArea.addEventListener('touchcancel', handleTouchEnd, { passive: true });
    messagesArea.addEventListener('scroll', handleScroll, { passive: true });

    const subscribe = <TListener>(listeners: Set<TListener>, listener: TListener): (() => void) => {
        if (disposed) {
            throw new Error('Cannot subscribe to a disposed main timeline coordinator');
        }
        listeners.add(listener);
        return () => {
            listeners.delete(listener);
        };
    };

    const dispose = (): void => {
        if (disposed) {
            return;
        }
        disposed = true;
        coordinatorByArea.delete(messagesArea);
        mutationObserver.disconnect();
        resizeObserver.disconnect();
        resizeListeners.clear();
        mutationListeners.clear();
        nativeGestureSettledListeners.clear();
        resizeObservationCounts.clear();
        pendingFrameMeasures.clear();
        messagesArea.ownerDocument.removeEventListener('keydown', handleKeyboardScroll);
        messagesArea.removeEventListener('wheel', handleWheel);
        wheelScrollHandoff.dispose();
        messagesArea.removeEventListener('touchstart', handleTouchStart);
        messagesArea.removeEventListener('touchend', handleTouchEnd);
        messagesArea.removeEventListener('touchcancel', handleTouchEnd);
        messagesArea.removeEventListener('scroll', handleScroll);
        if (frameId !== null) {
            windowRef.cancelAnimationFrame(frameId);
            frameId = null;
        }
        if (nativeGestureSettleTimerId !== null) {
            windowRef.clearTimeout(nativeGestureSettleTimerId);
            nativeGestureSettleTimerId = null;
        }
    };

    const retain = (): void => {
        if (disposed) {
            throw new Error('Cannot retain a disposed main timeline coordinator');
        }
        referenceCount += 1;
    };
    const release = (): void => {
        if (referenceCount === 0) {
            return;
        }
        referenceCount -= 1;
        if (referenceCount === 0) {
            dispose();
        }
    };
    const coordinator: MainTimelineCoordinator = {
        beginProgrammaticScroll: () => beginMainTimelineProgrammaticScroll(messagesArea),
        scrollTo: (top, signal) => animateElementScroll(messagesArea, { top }, signal),
        scheduleFrame,
        cancelFrame,
        observeResize,
        subscribeResize: (listener) => subscribe(resizeListeners, listener),
        subscribeMutations: (listener) => subscribe(mutationListeners, listener),
        subscribeNativeGestureSettled: (listener) => subscribe(nativeGestureSettledListeners, listener),
        getCachedElementHeight: (element) => cachedHeightByElement.get(element) ?? null,
        isNativeGestureActive: () => nativeGesturePhase !== 'idle',
        release
    };
    return { coordinator, owner, messagesRoot, isScrolling: () => nativeGesturePhase !== 'idle' || windowRef.performance.now() < scrollSettlesAt, retain };
};

const acquireMainTimelineCoordinator = (messagesArea: HTMLElement, messagesRoot: HTMLElement, owner: PresentationOwner): MainTimelineCoordinator => {
    if (!isPresentationOwnerCurrent(owner)) throw createAbortError('Main timeline owner is no longer current');
    const windowRef = messagesArea.ownerDocument.defaultView;
    if (!windowRef || typeof windowRef.ResizeObserver !== 'function' || typeof windowRef.MutationObserver !== 'function') {
        throw new Error('ResizeObserver and MutationObserver are required for main timeline coordination');
    }
    if (typeof windowRef.requestAnimationFrame !== 'function' || typeof windowRef.cancelAnimationFrame !== 'function') {
        throw new Error('requestAnimationFrame is required for main timeline coordination');
    }
    const existing = coordinatorByArea.get(messagesArea) ?? null;
    if (existing) {
        if (existing.owner !== owner) throw new Error('Main timeline coordinator cannot change its captured presentation owner while retained');
        if (existing.messagesRoot !== messagesRoot) {
            throw new Error('Main timeline coordinator root cannot change while retained');
        }
        existing.retain();
        return existing.coordinator;
    }
    const created = createMainTimelineCoordinatorState(messagesArea, messagesRoot, windowRef, owner);
    coordinatorByArea.set(messagesArea, created);
    created.retain();
    return created.coordinator;
};

export { acquireMainTimelineCoordinator, isMainTimelineScrollInProgress };
export type { MainTimelineCoordinator, TimelineFrameMeasure, TimelineFrameWrite };
