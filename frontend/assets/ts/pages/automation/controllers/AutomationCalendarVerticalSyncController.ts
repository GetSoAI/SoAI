/* SoAI - Automation page calendar vertical sync controller [frontend/assets/ts/pages/automation/controllers/AutomationCalendarVerticalSyncController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { isWeekOrDayPeriod, periodMaxScrollTop } from '@pages/automation/controllers/AutomationCalendarPeriodScrollDomain.ts';
import { queryAutomationCalendarPeriods, queryAutomationNowLines } from '@pages/automation/dom.ts';

type CenterMode = 'none' | 'period' | 'end' | 'now';

interface AutomationCalendarVerticalSyncControllerDependencies {
    calendarRoot: HTMLElement;
    requestAnimationFrame: (callback: () => void) => number;
}

class AutomationCalendarVerticalSyncController {
    readonly #dependencies: AutomationCalendarVerticalSyncControllerDependencies;
    #scrollTop = 0;
    #scrollLeft = 0;
    #centerMode: CenterMode = 'period';
    #suppressInnerScrollCapture = false;
    #centerPeriod: HTMLElement | null = null;

    constructor(dependencies: AutomationCalendarVerticalSyncControllerDependencies) {
        this.#dependencies = dependencies;
    }

    reset(): void {
        this.#scrollTop = 0;
        this.#scrollLeft = 0;
        this.#centerMode = 'none';
        this.#suppressInnerScrollCapture = false;
        this.#centerPeriod = null;
    }

    requestCenterPeriodAfterNextRender(): void {
        this.#centerMode = 'period';
        this.#scrollTop = 0;
        this.#scrollLeft = 0;
    }

    requestCenterNowAfterNextRender(): void {
        this.#centerMode = 'now';
    }

    centerNow(): void {
        this.#centerMode = 'now';
        this.syncFromDom();
    }

    syncFromDom(previousBoundary: 'start' | 'end' = 'end'): void {
        const periods = queryAutomationCalendarPeriods(this.#dependencies.calendarRoot);
        const center = periods.find((period) => period.dataset['automationCenterPeriod'] === 'true') ?? null;
        if (center && center === this.#centerPeriod && this.#centerMode === 'none') {
            this.#scrollTop = center.scrollTop;
            this.#scrollLeft = center.scrollLeft;
        }
        this.#centerPeriod = center;
        let targetScrollTop = this.#scrollTop;
        if (this.#centerMode === 'now' && center) {
            targetScrollTop = this.#resolveNowScrollTop(center);
        } else if (this.#centerMode === 'end' && center) {
            targetScrollTop = periodMaxScrollTop(center);
        }
        this.#scrollTop = targetScrollTop;
        this.#suppressInnerScrollCapture = true;
        for (const period of periods) {
            const bufferedScrollTop = previousBoundary === 'end' && period.dataset['automationPeriodOffset'] === '-1' && isWeekOrDayPeriod(period) ? periodMaxScrollTop(period) : 0;
            const nextScrollTop = period === center ? targetScrollTop : bufferedScrollTop;
            if (period.scrollHeight > period.clientHeight && Math.abs(period.scrollTop - nextScrollTop) > 0.5) {
                period.scrollTop = nextScrollTop;
            }
            if (Math.abs(period.scrollLeft - this.#scrollLeft) > 0.5) period.scrollLeft = this.#scrollLeft;
        }
        this.#dependencies.requestAnimationFrame(() => {
            this.#suppressInnerScrollCapture = false;
        });
        this.#centerMode = 'none';
    }

    handleInnerScroll(event: Event, isLocked: boolean): void {
        if (this.#suppressInnerScrollCapture || isLocked) {
            return;
        }
        const target = event.target;
        if (!(target instanceof HTMLElement)) {
            return;
        }
        if (!target.classList.contains('automation-calendar-period') || target.dataset['automationCenterPeriod'] !== 'true') {
            return;
        }
        this.#scrollTop = target.scrollTop;
        this.#scrollLeft = target.scrollLeft;
    }

    requestPeriodBoundaryAfterNextRender(boundary: 'start' | 'end'): void {
        this.#scrollTop = 0;
        this.#centerMode = boundary === 'end' ? 'end' : 'period';
    }

    #resolveNowScrollTop(period: HTMLElement): number {
        const nowLines = queryAutomationNowLines(period);
        const nowLine = nowLines[0];
        if (!nowLine) {
            return 0;
        }
        const periodRect = measureLayoutBox(period);
        const lineRect = measureLayoutBox(nowLine);
        const topPx = period.scrollTop + (lineRect.top - periodRect.top);
        const centered = topPx - period.clientHeight / 2;
        const max = Math.max(0, period.scrollHeight - period.clientHeight);
        return clampNumber(centered, 0, max);
    }
}

export { AutomationCalendarVerticalSyncController };
