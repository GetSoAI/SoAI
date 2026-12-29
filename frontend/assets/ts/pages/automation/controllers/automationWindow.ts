/* SoAI - Automation page window [frontend/assets/ts/pages/automation/controllers/automationWindow.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { addDays, buildMonthGrid, buildWeekDays, type WeekStart, startOfDay } from '@core/time/localCalendar.ts';
import type { AutomationViewMode } from '@pages/automation/types.ts';
import { resolveAutomationWeekStart } from '@pages/automation/widgets/calendar/locale.ts';

interface WindowBase {
    fromUtcMs: number;
    toUtcMs: number;
    focusDate: Date;
    selectedDate: Date;
    firstDay: WeekStart;
}

interface BufferedAutomationWindow {
    periods: readonly BufferedAutomationWindowEntry[];
    fromUtcMs: number;
    toUtcMs: number;
    signature: string;
}

interface BufferedAutomationWindowEntry {
    offset: number;
    signature: string;
    window: AutomationWindow;
}

type MonthWindow = WindowBase & { viewMode: 'month'; monthGrid: Date[] };
type WeekWindow = WindowBase & { viewMode: 'week'; weekDays: Date[] };
type DayWindow = WindowBase & { viewMode: 'day'; day: Date };
type AutomationWindow = MonthWindow | WeekWindow | DayWindow;
type AutomationWindowState = { viewMode: AutomationViewMode; focusDateUtcMs: number; selectedDateUtcMs: number };
type AutomationBufferedPeriodOffset = -1 | 0 | 1;

const AUTOMATION_BUFFERED_PERIOD_OFFSETS: readonly AutomationBufferedPeriodOffset[] = [-1, 0, 1];

const shiftFocusDateForView = (viewMode: AutomationViewMode, focusDateUtcMs: number, offset: number): number => {
    const focusDate = startOfDay(new Date(focusDateUtcMs));
    if (viewMode === 'month') {
        return new Date(focusDate.getFullYear(), focusDate.getMonth() + offset, 1, 0, 0, 0, 0).getTime();
    }
    if (viewMode === 'week') {
        return startOfDay(addDays(focusDate, offset * 7)).getTime();
    }
    return startOfDay(addDays(focusDate, offset)).getTime();
};

const buildWindowSignature = (window: AutomationWindow): string => `${window.viewMode}:${String(window.fromUtcMs)}:${String(window.toUtcMs)}`;

const resolveAutomationWindow = (state: AutomationWindowState, firstDay: WeekStart = resolveAutomationWeekStart()): AutomationWindow => {
    const focusDate = startOfDay(new Date(state.focusDateUtcMs));
    const selectedDate = startOfDay(new Date(state.selectedDateUtcMs));

    if (state.viewMode === 'month') {
        const monthGrid = buildMonthGrid(focusDate, firstDay);
        const monthStart = monthGrid[0];
        const monthEnd = monthGrid[monthGrid.length - 1];
        if (!monthStart || !monthEnd) {
            throw new Error('Month grid must provide start and end dates');
        }
        return {
            viewMode: 'month',
            focusDate,
            selectedDate,
            firstDay,
            monthGrid,
            fromUtcMs: startOfDay(monthStart).getTime(),
            toUtcMs: startOfDay(addDays(monthEnd, 1)).getTime()
        };
    }
    if (state.viewMode === 'week') {
        const weekDays = buildWeekDays(focusDate, firstDay);
        const weekStart = weekDays[0];
        const weekEnd = weekDays[weekDays.length - 1];
        if (!weekStart || !weekEnd) {
            throw new Error('Week days must provide start and end dates');
        }
        return {
            viewMode: 'week',
            focusDate,
            selectedDate,
            firstDay,
            weekDays,
            fromUtcMs: startOfDay(weekStart).getTime(),
            toUtcMs: startOfDay(addDays(weekEnd, 1)).getTime()
        };
    }
    return {
        viewMode: 'day',
        focusDate,
        selectedDate,
        firstDay,
        day: selectedDate,
        fromUtcMs: selectedDate.getTime(),
        toUtcMs: startOfDay(addDays(selectedDate, 1)).getTime()
    };
};

const resolveBufferedAutomationWindow = (state: AutomationWindowState, firstDay: WeekStart = resolveAutomationWeekStart()): BufferedAutomationWindow => {
    const periods = AUTOMATION_BUFFERED_PERIOD_OFFSETS.map((offset) => {
        const focusDateUtcMs = shiftFocusDateForView(state.viewMode, state.focusDateUtcMs, offset);
        const window = resolveAutomationWindow({ ...state, focusDateUtcMs, selectedDateUtcMs: offset === 0 ? state.selectedDateUtcMs : focusDateUtcMs }, firstDay);
        return { offset, window, signature: buildWindowSignature(window) };
    });
    const first = periods[0];
    const last = periods[periods.length - 1];
    if (!first || !last) {
        throw new Error('Buffered automation window must not be empty');
    }
    return {
        periods,
        fromUtcMs: first.window.fromUtcMs,
        toUtcMs: last.window.toUtcMs,
        signature: periods.map((entry) => `${String(entry.offset)}:${entry.signature}`).join('|')
    };
};

const buildAutomationWindowSignature = (state: AutomationWindowState, firstDay?: WeekStart): string => buildWindowSignature(resolveAutomationWindow(state, firstDay));

const buildAutomationBufferedWindowSignature = (state: AutomationWindowState, firstDay?: WeekStart): string => resolveBufferedAutomationWindow(state, firstDay).signature;

export { AUTOMATION_BUFFERED_PERIOD_OFFSETS, buildAutomationBufferedWindowSignature, buildAutomationWindowSignature, resolveAutomationWindow, resolveBufferedAutomationWindow, shiftFocusDateForView };
export type { AutomationWindow, AutomationWindowState, BufferedAutomationWindow, BufferedAutomationWindowEntry, MonthWindow, WeekWindow, DayWindow };
