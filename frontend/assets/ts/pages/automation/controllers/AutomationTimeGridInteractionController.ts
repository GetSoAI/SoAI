/* SoAI - Automation page time grid interaction controller [frontend/assets/ts/pages/automation/controllers/AutomationTimeGridInteractionController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureLayoutBox, measureLayoutPoint } from '@core/layout/elementGeometry.ts';
import { bindDataActionListener } from '@core/dom/dataActionBinding.ts';
import { dom } from '@core/dom/dom.ts';
import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { easeOutCubic } from '@core/animations/chartMotion.ts';
import { parseMaxCssDurationMs } from '@core/animations/parseMaxCssDurationMs.ts';
import { scheduleRequiredRender, type PresentationFrameOutcome } from '@core/runtime/animationFrames.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { calculateScrollTopForBand, scrollElementTo } from '@core/scroll.ts';
import { requireIsoDateToUtcMs } from '@core/time/localCalendar.ts';
import { isFiniteNumber } from '@core/typeGuards.ts';
import { AUTOMATION_ACTION_TIME_GRID_CREATE_AT } from '@features/automation/public.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { formatAutomationCreateAtLabel } from '@pages/automation/controllers/automationZoneFormatters.ts';
import { requireAutomationTimeGridCanvasInner, resolveAutomationTimeGridCanvas } from '@pages/automation/dom.ts';
import type { AutomationCalendarTimeFormat, AutomationUiRefs } from '@pages/automation/types.ts';

interface InteractionDependencies {
    ui: AutomationUiRefs;
    openCreateModalAt: (scheduledAtUtcMs: number) => void;
    getTimeFormat: () => AutomationCalendarTimeFormat;
    hourHeightPx: number;
}

const DAY_LAST_SLOT_MINUTES = 24 * 60 - 15;
const KEYBOARD_MINUTE_ADJUSTMENTS: Readonly<Record<string, number>> = { ArrowUp: -15, ArrowDown: 15, PageUp: -60, PageDown: 60 };

const resolveMinutesFromPointer = (canvasInner: HTMLElement, clientY: number, hourHeightPx: number): number => {
    const rect = measureLayoutBox(canvasInner);
    const yCoordinate = clientY - rect.top;
    const minutes = (yCoordinate / hourHeightPx) * 60;
    return clampNumber(minutes, 0, 24 * 60 - 1);
};

const snapshotMinutes = (minutes: number, snapshot: number): number => {
    const snapped = Math.round(minutes / snapshot) * snapshot;
    return clampNumber(snapped, 0, 24 * 60 - snapshot);
};

const isTimeGridCreateAction = (value: string | undefined): value is typeof AUTOMATION_ACTION_TIME_GRID_CREATE_AT => value === AUTOMATION_ACTION_TIME_GRID_CREATE_AT;

const isKeyboardCreateButton = (element: Element | null): element is HTMLButtonElement => element instanceof HTMLButtonElement && element.dataset['automationKeyboardCreate'] === 'true';

const readKeyboardMinutes = (button: HTMLButtonElement): number => clampNumber(Number(button.dataset['keyboardMinutes'] ?? 540), 0, DAY_LAST_SLOT_MINUTES);

class AutomationTimeGridInteractionController {
    readonly #dependencies: InteractionDependencies;
    #highlightedSlot: HTMLElement | null = null;
    #cancelKeyboardScrollFrame: (() => void) | null = null;
    readonly #cancelPendingKeyboardScroll = (): void => {
        this.#cancelKeyboardScrollFrame?.();
        this.#cancelKeyboardScrollFrame = null;
    };

    constructor(dependencies: InteractionDependencies) {
        if (!isFiniteNumber(dependencies.hourHeightPx) || dependencies.hourHeightPx <= 0) {
            throw new Error('Automation time grid hour height must be a positive finite number');
        }
        this.#dependencies = dependencies;
    }

    connect(signal: AbortSignal): void {
        const root = this.#dependencies.ui.calendarRoot;
        bindDataActionListener({ root, eventType: 'click', signal, isAction: isTimeGridCreateAction, preventDefault: 'never', onAction: ({ event, actionElement }): void => this.onCalendarCreateClick(event, actionElement) });
        bindDataActionListener({ root, eventType: 'keydown', signal, isAction: isTimeGridCreateAction, preventDefault: 'never', onAction: ({ event, actionElement }): void => this.onCalendarCreateKeydown(event, actionElement) });
        root.addEventListener('pointermove', this.#onPointerHover, { signal });
        root.addEventListener('pointerleave', this.#onPointerHover, { signal });
        root.addEventListener('focusin', this.#onFocusIn, { signal });
        root.addEventListener('focusout', this.#onFocusOut, { signal });
        root.addEventListener('pointerdown', this.#cancelPendingKeyboardScroll, { signal });
        root.addEventListener('wheel', this.#cancelPendingKeyboardScroll, { signal, passive: true });
    }

    destroy(): void {
        this.#cancelPendingKeyboardScroll();
        this.#clearHighlight();
    }

    onCalendarCreateClick(event: Event, actionElement: HTMLElement): void {
        if (isKeyboardCreateButton(actionElement)) {
            this.#openCreateAtMinutes(actionElement.dataset['date'] ?? '', readKeyboardMinutes(actionElement));
            return;
        }
        if (!(event instanceof MouseEvent)) {
            return;
        }
        if (actionElement.dataset['automationDayCanvas'] === 'true') {
            this.#openCreateAtCanvasPoint(actionElement, actionElement.dataset['date'] ?? '', measureLayoutPoint(event, actionElement).y);
            return;
        }
        if (actionElement.dataset['automationWeekColumn'] === 'true') {
            const canvas = resolveAutomationTimeGridCanvas(actionElement);
            this.#openCreateAtCanvasPoint(canvas, actionElement.dataset['date'] ?? '', measureLayoutPoint(event, canvas).y);
        }
    }

    onCalendarCreateKeydown(event: Event, actionElement: HTMLElement): void {
        if (!(event instanceof KeyboardEvent) || !isKeyboardCreateButton(actionElement)) return;
        const adjustment = KEYBOARD_MINUTE_ADJUSTMENTS[event.key];
        if (adjustment === undefined && event.key !== 'Home' && event.key !== 'End') return;
        event.preventDefault();
        const nextMinutes = event.key === 'Home' ? 0 : event.key === 'End' ? DAY_LAST_SLOT_MINUTES : clampNumber(readKeyboardMinutes(actionElement) + (adjustment ?? 0), 0, DAY_LAST_SLOT_MINUTES);
        actionElement.dataset['keyboardMinutes'] = String(nextMinutes);
        const label = formatAutomationCreateAtLabel(actionElement.dataset['date'] ?? '', nextMinutes, this.#dependencies.getTimeFormat());
        actionElement.setAttribute('aria-label', label);
        setTooltipText(actionElement, label);
        this.#showKeyboardSlot(actionElement);
    }

    readonly #onFocusIn = (event: FocusEvent): void => {
        if (event.target instanceof HTMLButtonElement && isKeyboardCreateButton(event.target)) this.#showKeyboardSlot(event.target);
    };

    readonly #onFocusOut = (event: FocusEvent): void => {
        if (!(event.target instanceof HTMLButtonElement) || !isKeyboardCreateButton(event.target)) return;
        this.#cancelPendingKeyboardScroll();
        if (this.#highlightedSlot?.classList.contains('is-keyboard-slot')) this.#clearHighlight();
    };

    #showKeyboardSlot(button: HTMLButtonElement): void {
        const container = button.parentElement;
        if (!container) return;
        const canvasInner = requireAutomationTimeGridCanvasInner(resolveAutomationTimeGridCanvas(container));
        const topPx = (readKeyboardMinutes(button) / 60) * this.#dependencies.hourHeightPx;
        canvasInner.style.setProperty('--automation-keyboard-top', `${topPx}px`);
        this.#highlightSlot(canvasInner, 'is-keyboard-slot');
        const period = button.closest('.automation-calendar-period');
        if (period instanceof HTMLElement) {
            const periodBounds = measureLayoutBox(period);
            const header = dom.resolve('.automation-week-header', period);
            const topInset = header && getComputedStyle(header).position === 'sticky' ? measureLayoutBox(header).height : 0;
            const top = calculateScrollTopForBand({ viewportTop: periodBounds.top, viewportHeight: period.clientHeight, scrollTop: period.scrollTop, scrollHeight: period.scrollHeight }, { top: measureLayoutBox(canvasInner).top + topPx, height: this.#dependencies.hourHeightPx / 4 }, { onlyIfOutside: true, topInset });
            this.#cancelPendingKeyboardScroll();
            const startTop = period.scrollTop;
            const duration = Math.abs(top - startTop) <= 0.5 ? 0 : scaleAnimationDurationMs(parseMaxCssDurationMs(getComputedStyle(period).getPropertyValue('--duration-240')), period);
            const startedAt = performance.now();
            const animate = (outcome: PresentationFrameOutcome): void => {
                this.#cancelKeyboardScrollFrame = null;
                if (!period.isConnected || period.dataset['automationCenterPeriod'] !== 'true') return;
                const progress = outcome === 'hidden' || duration === 0 ? 1 : clampNumber((performance.now() - startedAt) / duration, 0, 1);
                scrollElementTo(period, { top: startTop + (top - startTop) * easeOutCubic(progress), behavior: 'instant' });
                if (progress < 1) this.#cancelKeyboardScrollFrame = scheduleRequiredRender(animate);
            };
            this.#cancelKeyboardScrollFrame = scheduleRequiredRender(animate);
        }
    }

    #openCreateAtCanvasPoint(canvas: HTMLElement, isoDate: string, clientY: number): void {
        const startUtcMs = requireIsoDateToUtcMs(isoDate, 'Automation time grid date');
        const minutes = resolveMinutesFromPointer(requireAutomationTimeGridCanvasInner(canvas), clientY, this.#dependencies.hourHeightPx);
        this.#openCreateAtMinutes(isoDate, snapshotMinutes(minutes, 15), startUtcMs);
    }

    #openCreateAtMinutes(isoDate: string, minutes: number, startUtcMs = requireIsoDateToUtcMs(isoDate, 'Automation time grid date')): void {
        const date = new Date(startUtcMs);
        date.setHours(Math.floor(minutes / 60), minutes % 60, 0, 0);
        this.#dependencies.openCreateModalAt(date.getTime());
    }

    readonly #onPointerHover = (event: PointerEvent): void => {
        if (event.pointerType && event.pointerType !== 'mouse') return;
        const slot = event.target;
        if (slot instanceof HTMLElement && slot.classList.contains('automation-time-grid-slot')) {
            this.#highlightSlot(slot, 'is-hovering');
        } else if (this.#highlightedSlot?.classList.contains('is-hovering')) {
            this.#clearHighlight();
        }
    };

    #highlightSlot(slot: HTMLElement, state: 'is-keyboard-slot' | 'is-hovering'): void {
        if (this.#highlightedSlot === slot) return;
        this.#clearHighlight();
        this.#highlightedSlot = slot;
        slot.classList.add(state);
    }

    #clearHighlight(): void {
        this.#highlightedSlot?.classList.remove('is-hovering', 'is-keyboard-slot');
        this.#highlightedSlot = null;
    }
}

export { AutomationTimeGridInteractionController };
