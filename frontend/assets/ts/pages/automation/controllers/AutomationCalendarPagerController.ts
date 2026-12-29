/* SoAI - Automation page calendar pager controller [frontend/assets/ts/pages/automation/controllers/AutomationCalendarPagerController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { clampNumber } from '@core/primitives/clampNumber.ts';
import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';

import { isWeekOrDayPeriod, periodMaxScrollTop, resolveCenteredPeriod } from '@pages/automation/controllers/AutomationCalendarPeriodScrollDomain.ts';
import { AutomationCalendarVerticalSyncController } from '@pages/automation/controllers/AutomationCalendarVerticalSyncController.ts';
import { AutomationCalendarWheelPagingController } from '@pages/automation/controllers/AutomationCalendarWheelPagingController.ts';
import { PagerGestureRecognizerController, type PagerCommitDirection } from '@pages/automation/controllers/pager/PagerGestureRecognizerController.ts';
import { AutomationCalendarMomentumController } from '@pages/automation/controllers/pager/AutomationCalendarMomentumController.ts';
import { PagerTrackAnimatorController } from '@pages/automation/controllers/pager/PagerTrackAnimatorController.ts';
import { optionalAutomationCalendarScroll, optionalAutomationCalendarTrack } from '@pages/automation/dom.ts';

type NavigationSource = 'toolbar' | 'scroll';

interface AutomationCalendarPagerControllerDependencies {
    calendarRoot: HTMLElement;
    requestShift: (offset: -1 | 1) => Promise<void>;
    requestAnimationFrame: (callback: () => void) => number;
    setTimeout: (callback: () => void, delay: number) => number | null;
    clearTimer: (timerId: number | null | undefined) => void;
}

class AutomationCalendarPagerController {
    readonly #dependencies: AutomationCalendarPagerControllerDependencies;
    readonly #animator: PagerTrackAnimatorController;
    readonly #gesture: PagerGestureRecognizerController;
    readonly #momentum: AutomationCalendarMomentumController;
    readonly #wheelPaging: AutomationCalendarWheelPagingController;
    readonly #verticalSync: AutomationCalendarVerticalSyncController;
    readonly #commitGeneration = new SequenceToken();
    #centerPeriod: HTMLElement | null = null;
    #resizeObserver: ResizeObserver | null = null;
    #navigationSource: NavigationSource | null = null;
    #connected = false;
    #connectionSignal: AbortSignal | null = null;
    #dragScrollElement: HTMLElement | null = null;
    #dragStartScrollTop = 0;
    #dragMaxScrollTop = 0;
    #dragStartPagingOffsetPx = 0;
    readonly #onViewportWheel = (event: WheelEvent): void => {
        this.#handleWheel(event);
    };
    readonly #onViewportScrollCapture = (event: Event): void => {
        this.#onInnerScroll(event);
    };
    readonly #onKeydown = (): void => this.#momentum.cancel();
    readonly #onAbort = (): void => {
        this.disconnect();
    };

    constructor(dependencies: AutomationCalendarPagerControllerDependencies) {
        this.#dependencies = dependencies;
        this.#animator = new PagerTrackAnimatorController({
            resolveTrack: () => this.#resolveTrack(),
            requestAnimationFrame: dependencies.requestAnimationFrame,
            setTimeout: dependencies.setTimeout,
            clearTimer: dependencies.clearTimer
        });
        this.#gesture = new PagerGestureRecognizerController({
            viewport: this.#requireViewport(),
            isLocked: () => this.#navigationSource !== null,
            getViewportHeightPx: () => this.#resolveViewportHeight(),
            callbacks: {
                onPointerStart: () => this.#momentum.cancel(),
                onDragStart: () => this.#onDragStart(),
                onDragMove: (delta) => this.#onDragMove(delta),
                onDragCancel: () => {
                    this.#dragScrollElement = null;
                    this.#animator.resetInstant();
                },
                onDragCommit: (direction, velocityPxMs) => this.#onGestureCommit(direction, velocityPxMs)
            }
        });
        this.#momentum = new AutomationCalendarMomentumController({
            setTimeout: dependencies.setTimeout,
            clearTimer: dependencies.clearTimer
        });
        this.#wheelPaging = new AutomationCalendarWheelPagingController({
            calendarRoot: dependencies.calendarRoot,
            resolveViewportHeightPx: () => this.#resolveViewportHeight(),
            isLocked: () => this.#navigationSource !== null,
            isDragging: () => this.#gesture.isDragging()
        });
        this.#verticalSync = new AutomationCalendarVerticalSyncController({
            calendarRoot: dependencies.calendarRoot,
            requestAnimationFrame: dependencies.requestAnimationFrame
        });
    }

    connect(signal: AbortSignal): void {
        if (signal.aborted || this.#connected) {
            return;
        }
        const viewport = this.#resolveViewport();
        if (!viewport) {
            return;
        }
        this.#connectionSignal = signal;
        this.#gesture.connect(signal);
        this.#syncViewportHeight();
        this.#resizeObserver = new ResizeObserver(() => this.#syncViewportHeight());
        this.#resizeObserver.observe(viewport);
        viewport.addEventListener('wheel', this.#onViewportWheel, { signal, passive: false });
        viewport.addEventListener('scroll', this.#onViewportScrollCapture, { signal, capture: true });
        viewport.addEventListener('keydown', this.#onKeydown, { signal });
        this.#connected = true;
        signal.addEventListener('abort', this.#onAbort, { once: true });
    }

    disconnect(): void {
        this.cancelPendingCommit();
        this.#gesture.disconnect();
        const viewport = this.#resolveViewport();
        viewport?.removeEventListener('wheel', this.#onViewportWheel);
        viewport?.removeEventListener('scroll', this.#onViewportScrollCapture, true);
        viewport?.removeEventListener('keydown', this.#onKeydown);
        this.#connectionSignal?.removeEventListener('abort', this.#onAbort);
        this.#connectionSignal = null;
        this.#connected = false;
        this.#resizeObserver?.disconnect();
        this.#resizeObserver = null;
        this.#centerPeriod = null;
        this.#verticalSync.reset();
        this.#animator.disconnect();
    }

    requestCenterPeriodAfterNextRender(): void {
        if (!this.#connected) {
            return;
        }
        this.cancelPendingCommit();
        this.#verticalSync.requestCenterPeriodAfterNextRender();
    }

    requestCenterNowAfterNextRender(): void {
        if (!this.#connected) {
            return;
        }
        this.cancelPendingCommit();
        this.#verticalSync.requestCenterNowAfterNextRender();
    }

    centerNowNow(): void {
        if (!this.#connected) {
            return;
        }
        this.cancelPendingCommit();
        this.#verticalSync.centerNow();
    }

    cancelPendingCommit(): void {
        this.#commitGeneration.invalidate();
        this.#navigationSource = null;
        this.#momentum.cancel();
        this.#gesture.cancel();
        this.#dragScrollElement = null;
        this.#wheelPaging.reset();
        this.#animator.resetInstant();
    }

    syncFromDom(): void {
        if (!this.#connected) {
            return;
        }
        const center = resolveCenteredPeriod(this.#dependencies.calendarRoot);
        if (center !== this.#centerPeriod) {
            this.cancelPendingCommit();
            this.#centerPeriod = center;
        }
        this.#verticalSync.syncFromDom(this.#navigationSource === 'toolbar' ? 'start' : 'end');
    }

    async animateVisiblePeriod(direction: -1 | 1, source: NavigationSource = 'toolbar'): Promise<void> {
        if (!this.#connected || this.#navigationSource !== null || this.#gesture.isDragging()) {
            return;
        }
        const height = this.#resolveViewportHeight();
        if (height <= 0) {
            return;
        }
        this.#verticalSync.syncFromDom(source === 'toolbar' ? 'start' : 'end');
        await this.#runCommitSequence(direction, height, source);
    }

    #onDragStart(): void {
        this.#momentum.cancel();
        this.#verticalSync.syncFromDom();
        this.#dragStartPagingOffsetPx = this.#animator.beginDrag(this.#resolveViewportHeight());
        this.#dragScrollElement = null;
        this.#dragStartScrollTop = 0;
        this.#dragMaxScrollTop = 0;
        const period = resolveCenteredPeriod(this.#dependencies.calendarRoot);
        if (!period || !isWeekOrDayPeriod(period)) {
            return;
        }
        const maxScrollTop = periodMaxScrollTop(period);
        if (maxScrollTop <= 0) {
            return;
        }
        this.#dragScrollElement = period;
        this.#dragStartScrollTop = period.scrollTop;
        this.#dragMaxScrollTop = maxScrollTop;
    }

    #onDragMove(pointerDeltaPx: number): number {
        const deltaPx = pointerDeltaPx + this.#dragStartPagingOffsetPx;
        const height = this.#resolveViewportHeight();
        const scrollElement = this.#dragScrollElement;
        if (!scrollElement) {
            const paging = clampNumber(deltaPx, -height, height);
            this.#animator.updateDrag(paging, height);
            return paging;
        }
        const clamped = clampNumber(this.#dragStartScrollTop - deltaPx, 0, this.#dragMaxScrollTop);
        scrollElement.scrollTop = clamped;
        const paging = clampNumber(deltaPx - (this.#dragStartScrollTop - clamped), -height, height);
        this.#animator.updateDrag(paging, height);
        return paging;
    }

    #onGestureCommit(direction: PagerCommitDirection | null, velocityPxMs: number): void {
        if (!this.#connected) {
            return;
        }
        const height = this.#resolveViewportHeight();
        if (direction === null || height <= 0) {
            if (this.#dragScrollElement) {
                this.#momentum.start(this.#dragScrollElement, -velocityPxMs);
            }
            terminateHandledPromise(this.#animator.animateTo(0, Math.max(height, 1)));
            return;
        }
        void this.#runCommitSequence(direction, height, 'scroll').catch((error) => this.#handleNavigationError(error));
    }

    async #runCommitSequence(direction: PagerCommitDirection, height: number, source: NavigationSource): Promise<void> {
        const generation = this.#commitGeneration.next();
        this.#navigationSource = source;
        this.#momentum.cancel();
        try {
            const completed = await this.#animator.animateTo(direction === 1 ? -height : height, height);
            if (completed && this.#connected && this.#commitGeneration.isActive(generation)) {
                const startAtTop = direction === 1 || (source === 'toolbar' && this.#centerPeriod !== null && isWeekOrDayPeriod(this.#centerPeriod));
                this.#verticalSync.requestPeriodBoundaryAfterNextRender(startAtTop ? 'start' : 'end');
                await this.#dependencies.requestShift(direction);
            }
        } finally {
            if (this.#commitGeneration.isActive(generation)) {
                this.#navigationSource = null;
                this.#animator.resetInstant();
            }
        }
    }

    #handleWheel(event: WheelEvent): void {
        if (!this.#connected) {
            return;
        }
        this.#momentum.cancel();
        const decision = this.#wheelPaging.handleWheel(event);
        if (!decision) {
            return;
        }
        void this.animateVisiblePeriod(decision.direction, 'scroll').catch((error) => this.#handleNavigationError(error));
    }

    #onInnerScroll(event: Event): void {
        if (!this.#connected) {
            return;
        }
        this.#verticalSync.handleInnerScroll(event, this.#navigationSource !== null);
    }

    #resolveViewport(): HTMLElement | null {
        return optionalAutomationCalendarScroll(this.#dependencies.calendarRoot);
    }

    #requireViewport(): HTMLElement {
        const viewport = this.#resolveViewport();
        if (!viewport) {
            throw new Error('Automation calendar viewport missing');
        }
        return viewport;
    }

    #resolveViewportHeight(): number {
        const viewport = this.#resolveViewport();
        return viewport ? viewport.clientHeight : 0;
    }

    #syncViewportHeight(): void {
        const viewport = this.#resolveViewport();
        if (!viewport || viewport.clientHeight <= 0) return;
        const height = `${viewport.clientHeight}px`;
        if (viewport.style.getPropertyValue('--automation-calendar-viewport-height') === height) return;
        this.cancelPendingCommit();
        viewport.style.setProperty('--automation-calendar-viewport-height', height);
        this.#verticalSync.syncFromDom();
    }

    #resolveTrack(): HTMLElement | null {
        return optionalAutomationCalendarTrack(this.#dependencies.calendarRoot);
    }

    #handleNavigationError(error: Error): void {
        errorHandler.debug('AutomationCalendarPagerController', 'Calendar pager navigation failed', ensureError(error));
    }
}

export { AutomationCalendarPagerController };
