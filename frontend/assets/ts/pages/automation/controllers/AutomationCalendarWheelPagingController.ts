/* SoAI - Automation page calendar wheel paging controller [frontend/assets/ts/pages/automation/controllers/AutomationCalendarWheelPagingController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { normalizeWheelDeltaPx } from '@core/ui/controls/wheelDelta.ts';
import { isMonthPeriod, isPeriodAtBottom, isPeriodAtTop, isWeekOrDayPeriod, resolveCenteredPeriod } from '@pages/automation/controllers/AutomationCalendarPeriodScrollDomain.ts';

type WheelPagingDecision = { direction: -1 | 1 };

interface AutomationCalendarWheelPagingControllerDependencies {
    calendarRoot: HTMLElement;
    resolveViewportHeightPx: () => number;
    isLocked: () => boolean;
    isDragging: () => boolean;
}

const WHEEL_DEBOUNCE_MS = 400;
const WHEEL_THRESHOLD_PX = 40;
const WHEEL_ACCUM_RESET_MS = 160;

class AutomationCalendarWheelPagingController {
    readonly #dependencies: AutomationCalendarWheelPagingControllerDependencies;
    #lastWheelAtMs = -Infinity;
    #wheelAccumPx = 0;
    #wheelAccumAtMs = 0;

    constructor(dependencies: AutomationCalendarWheelPagingControllerDependencies) {
        this.#dependencies = dependencies;
    }

    reset(): void {
        this.#wheelAccumPx = 0;
        this.#wheelAccumAtMs = 0;
    }

    handleWheel(event: WheelEvent): WheelPagingDecision | null {
        if (event.defaultPrevented || event.ctrlKey || event.metaKey) {
            return null;
        }

        const pageSizePx = this.#dependencies.resolveViewportHeightPx();
        const rawDy = normalizeWheelDeltaPx(event.deltaY, event.deltaMode, pageSizePx);

        const absX = Math.abs(normalizeWheelDeltaPx(event.deltaX, event.deltaMode, pageSizePx));
        const absY = Math.abs(rawDy);

        if (absY === 0 || absX > absY || pageSizePx <= 0) {
            this.#wheelAccumPx = 0;
            return null;
        }
        if (this.#dependencies.isLocked() || this.#dependencies.isDragging()) {
            event.preventDefault();
            this.#wheelAccumPx = 0;
            return null;
        }
        const pagingDeltaPx = this.#resolvePagingWheelDelta(event, rawDy);
        if (pagingDeltaPx === 0) {
            this.#wheelAccumPx = 0;
            return null;
        }

        const now = performance.now();
        event.preventDefault();

        if (now - this.#wheelAccumAtMs > WHEEL_ACCUM_RESET_MS || Math.sign(this.#wheelAccumPx) !== Math.sign(pagingDeltaPx)) {
            this.#wheelAccumPx = 0;
        }
        this.#wheelAccumAtMs = now;
        this.#wheelAccumPx += pagingDeltaPx;

        if (Math.abs(this.#wheelAccumPx) < WHEEL_THRESHOLD_PX) {
            return null;
        }
        if (now - this.#lastWheelAtMs < WHEEL_DEBOUNCE_MS) {
            this.#wheelAccumPx = 0;
            return null;
        }
        this.#lastWheelAtMs = now;
        const direction: -1 | 1 = this.#wheelAccumPx > 0 ? 1 : -1;
        this.#wheelAccumPx = 0;
        return { direction };
    }

    #resolvePagingWheelDelta(event: WheelEvent, deltaPx: number): number {
        const center = resolveCenteredPeriod(this.#dependencies.calendarRoot);
        if (!center) return 0;
        if (event.shiftKey || isMonthPeriod(center)) return deltaPx;
        if (!(event.target instanceof Element) || event.target.closest('.automation-calendar-period') !== center || !isWeekOrDayPeriod(center)) return 0;
        return (deltaPx > 0 && isPeriodAtBottom(center)) || (deltaPx < 0 && isPeriodAtTop(center)) ? deltaPx : 0;
    }
}

export { AutomationCalendarWheelPagingController };
export type { WheelPagingDecision };
