/* SoAI - Automation page renderer [frontend/assets/ts/pages/automation/controllers/AutomationPageRenderer.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { uiHtml, uiText } from '@core/security/uiHtml.ts';
import { setSelectValueAndSyncDefault } from '@core/dom/selectSelection.ts';
import { reconcileRepeatedElementChildrenFromTrustedHtml } from '@core/dom/childNodeReconciliation.ts';
import { i18n } from '@core/i18n/index.ts';
import { isSameDay } from '@core/time/localCalendar.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import { setStatusSurface } from '@core/ui/statusSurface.ts';
import { formatAutomationRunWhen, formatAutomationViewLabel, formatRangeTitle } from '@pages/automation/formatting/service.ts';
import { renderAutomationCalendar, type AutomationCalendarRenderCache } from '@pages/automation/controllers/automationCalendarPresentation.ts';
import type { AutomationPageDataStatus } from '@pages/automation/controllers/AutomationPageDataController.ts';
import { resolveAutomationWindow, type AutomationWindow } from '@pages/automation/controllers/automationWindow.ts';
import { syncSegmentedControl } from '@core/ui/controls/segmentedcontrol/view.ts';
import { renderAutomationsListView } from '@pages/automation/rendering/automationsListView.ts';
import { renderWindowRunsListView } from '@pages/automation/rendering/windowRunsListView.ts';
import type { AutomationDefinitionResponse, AutomationOccurrenceResponse } from '@features/automation/public.ts';
import type { AutomationPageState, AutomationUiRefs, AutomationViewMode } from '@pages/automation/types.ts';

interface RenderHost {
    ui: AutomationUiRefs;
    replaceElementContent: (element: Element, content: string | TrustedHtml, options?: { escape?: boolean }) => void;
    flushDOMUpdates: () => void;
    hourHeightPx: number;
    getIconSync: (icon: IconName, options?: IconOptions) => TrustedHtml;
}

const applyAccentVariant = (button: HTMLButtonElement, isAccent: boolean): void => {
    button.classList.toggle('ui-variant-accent', isAccent);
    button.classList.toggle('ui-variant-neutral', !isAccent);
};

const isCurrentRange = (window: AutomationWindow, now: Date): boolean => {
    switch (window.viewMode) {
        case 'month':
            return window.focusDate.getFullYear() === now.getFullYear() && window.focusDate.getMonth() === now.getMonth();
        case 'week':
            for (const day of window.weekDays) {
                if (isSameDay(day, now)) {
                    return true;
                }
            }
            return false;
        case 'day':
            return isSameDay(window.day, now);
    }
};

const renderViewToggle = (ui: AutomationUiRefs, active: AutomationViewMode): void => {
    syncSegmentedControl(ui.viewToggle, active);
    if (ui.viewChoice.value !== active) setSelectValueAndSyncDefault(ui.viewChoice, active);
    const label = formatAutomationViewLabel(active);
    ui.viewCycleLabel.textContent = label;
    ui.viewCycleButton.setAttribute('aria-label', label);
    setTooltipText(ui.viewCycleButton, label);
};

const renderRegistryOverlayToggle = (state: AutomationPageState, host: RenderHost): void => {
    const isOpen = state.registryOverlayOpen;
    const ui = host.ui;
    ui.root.classList.toggle('is-registry-overlay-open', isOpen);
    const label = isOpen ? i18n.t('automation.toolbar.showCalendar') : i18n.t('automation.toolbar.showRegistry');
    const iconName: IconName = isOpen ? 'panel-right-visible' : 'panel-hidden';
    const iconMarkup = renderIconSlot(host.getIconSync(iconName, { size: 16, strokeWidth: 1.5 }));
    host.replaceElementContent(ui.registryOverlayToggle, iconMarkup, { escape: false });
    ui.registryOverlayToggle.setAttribute('aria-label', label);
    setTooltipText(ui.registryOverlayToggle, label);
};

const renderDataRecovery = (state: AutomationPageState, ui: AutomationUiRefs, status: AutomationPageDataStatus): void => {
    ui.calendarRoot.dataset['stale'] = String(status.stale);
    ui.calendarRoot.dataset['lastSyncedAtMs'] = status.lastSyncedAtMs === null ? '' : String(status.lastSyncedAtMs);
    ui.dataRecovery.classList.toggle('u-hidden', !status.recoveryRequired);
    const message = status.lastSyncedAtMs === null ? i18n.t('common.errors.operationFailed') : i18n.t('automation.toolbar.staleDataSince', { time: formatAutomationRunWhen(status.lastSyncedAtMs, state.calendarSettings) });
    setStatusSurface({ surface: ui.dataRecoveryMessage, message: status.recoveryRequired ? message : null, tone: 'warning' });
};

const renderTodayButtonState = (state: AutomationPageState, ui: AutomationUiRefs, now: Date): void => {
    const isToday = isSameDay(new Date(state.selectedDateUtcMs), now);
    applyAccentVariant(ui.todayButton, isToday);
};

const renderAutomationPage = (
    state: AutomationPageState,
    host: RenderHost,
    options: {
        monthMaxChipsPerDay: number;
        calendarCache: AutomationCalendarRenderCache;
        registryAutomations: readonly AutomationDefinitionResponse[];
        selectedAutomationId: string | null;
        runningAutomationIds: ReadonlySet<string>;
        registryLimit: number;
        registryOffset: number;
        registryHasMore: boolean;
        visibleWindowRuns: readonly AutomationOccurrenceResponse[];
        dataStatus: AutomationPageDataStatus;
        preferencesCorrupt?: boolean | undefined;
        totalWindowRunsCount?: number | undefined;
        windowRunsSelectionActive?: boolean | undefined;
        windowRunsSelectedKeys?: ReadonlySet<string> | undefined;
    }
): string => {
    const isBlocked = options.preferencesCorrupt === true;
    host.ui.preferencesCorruptOverlay.classList.toggle('u-hidden', !isBlocked);
    host.ui.contentWrapper.setAttribute('aria-hidden', isBlocked ? 'true' : 'false');
    host.ui.root.classList.toggle('is-preferences-corrupt', isBlocked);
    if (isBlocked) {
        return '';
    }

    renderViewToggle(host.ui, state.viewMode);
    renderRegistryOverlayToggle(state, host);
    renderDataRecovery(state, host.ui, options.dataStatus);
    const window = resolveAutomationWindow(state);
    const now = new Date();
    renderTodayButtonState(state, host.ui, now);
    const registryScrollTop = host.ui.registryScroll.scrollTop;

    const rangeTitle = formatRangeTitle(window, state.calendarSettings);
    if (host.ui.rangeTitle.textContent !== rangeTitle) {
        host.replaceElementContent(host.ui.rangeTitle, uiHtml`<span class="automation-range-title-text">${uiText(rangeTitle)}</span>`, { escape: false });
    }
    host.ui.rangeTitle.dataset['viewMode'] = window.viewMode;
    setTooltipText(host.ui.rangeTitle, rangeTitle);
    host.ui.rangeTitle.classList.toggle('is-current-range', isCurrentRange(window, now));
    const renderedWindowSignature = renderAutomationCalendar(state, host, options.calendarCache, options.monthMaxChipsPerDay);
    reconcileRepeatedElementChildrenFromTrustedHtml({
        target: host.ui.automationsRoot,
        html: toTrustedUiHtml(
            renderAutomationsListView({
                automations: options.registryAutomations,
                selectedAutomationId: options.selectedAutomationId,
                runningAutomationIds: options.runningAutomationIds,
                calendarSettings: state.calendarSettings,
                registryLimit: options.registryLimit,
                registryOffset: options.registryOffset,
                registryHasMore: options.registryHasMore,
                getIconSync: host.getIconSync
            })
        )
    });
    reconcileRepeatedElementChildrenFromTrustedHtml({
        target: host.ui.windowRunsRoot,
        html: toTrustedUiHtml(
            renderWindowRunsListView({
                zones: options.visibleWindowRuns,
                totalCount: options.totalWindowRunsCount ?? state.zones.length,
                selectedZoneKey: state.selectedZoneKey,
                calendarSettings: state.calendarSettings,
                selectionActive: options.windowRunsSelectionActive === true,
                selectedKeys: options.windowRunsSelectedKeys ?? new Set<string>(),
                getIconSync: host.getIconSync
            })
        )
    });
    host.flushDOMUpdates();
    host.ui.registryScroll.scrollTop = registryScrollTop;
    return renderedWindowSignature;
};

export { renderAutomationPage };
export type { RenderHost };
