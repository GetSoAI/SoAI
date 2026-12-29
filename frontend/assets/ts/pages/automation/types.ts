/* SoAI - Automation page contracts [frontend/assets/ts/pages/automation/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { AutomationCalendarFirstDay, AutomationCalendarRangeTitleFormat, AutomationCalendarTimeFormat, AutomationCalendarWeekNumbering, AutomationRecurrence, AutomationViewMode, AutomationZoneStatus } from '@core/automation/protocols.ts';
import type { AutomationDefinitionResponse, AutomationOccurrenceResponse } from '@features/automation/public.ts';

interface AutomationCalendarSettings {
    firstDayOfWeek: AutomationCalendarFirstDay;
    showWeekNumbers: boolean;
    weekNumbering: AutomationCalendarWeekNumbering;
    timeFormat: AutomationCalendarTimeFormat;
    rangeTitleFormat: AutomationCalendarRangeTitleFormat;
    showRangeTitleWeekday: boolean;
}

interface AutomationInitialSelection {
    focusDateUtcMs: number;
    selectedDateUtcMs: number;
    selectedZoneKey: string;
}

interface AutomationUiRefs {
    root: HTMLElement;
    contentWrapper: HTMLElement;
    preferencesCorruptOverlay: HTMLElement;
    rangeTitle: HTMLElement;
    todayButton: HTMLButtonElement;
    calendarRoot: HTMLElement;
    registryRoot: HTMLElement;
    registryScroll: HTMLElement;
    automationsRoot: HTMLElement;
    windowRunsRoot: HTMLElement;
    splitter: HTMLElement;
    viewToggle: HTMLElement;
    viewChoice: HTMLSelectElement;
    viewCycleButton: HTMLButtonElement;
    viewCycleLabel: HTMLElement;
    registryOverlayToggle: HTMLButtonElement;
    dataRecovery: HTMLElement;
    dataRecoveryMessage: HTMLElement;
}

interface AutomationPreferences {
    viewMode: AutomationViewMode;
    splitLeftPercent: number;
    calendarSettings: AutomationCalendarSettings;
}

interface AutomationPageState {
    viewMode: AutomationViewMode;
    registryOverlayOpen: boolean;
    calendarSettings: AutomationCalendarSettings;
    focusDateUtcMs: number;
    selectedDateUtcMs: number;
    selectedZoneKey: string | null;
    splitLeftPercent: number;
    automations: readonly AutomationDefinitionResponse[];
    automationRegistryLimit: number;
    automationRegistryOffset: number;
    automationRegistryHasMore: boolean;
    zones: readonly AutomationOccurrenceResponse[];
}

export type { AutomationCalendarRangeTitleFormat, AutomationCalendarSettings, AutomationCalendarTimeFormat, AutomationInitialSelection, AutomationPageState, AutomationPreferences, AutomationRecurrence, AutomationUiRefs, AutomationViewMode, AutomationZoneStatus };
