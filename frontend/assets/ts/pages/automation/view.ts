/* SoAI - Automation page rendering [frontend/assets/ts/pages/automation/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml, uiAttr, uiHtml, uiText } from '@core/security/uiHtml.ts';
import { renderDropdownSelectControl } from '@core/ui/dropdown/selectControl.ts';
import { renderSegmentedControl } from '@core/ui/controls/segmentedcontrol/view.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import { AUTOMATION_ACTION_CYCLE_VIEW, AUTOMATION_ACTION_NAV_NEXT, AUTOMATION_ACTION_NAV_PREVIOUS, AUTOMATION_ACTION_NAV_TODAY, AUTOMATION_ACTION_OPEN_CALENDAR_SETTINGS_MODAL, AUTOMATION_ACTION_OPEN_CREATE_MODAL, AUTOMATION_ACTION_RESET_PREFERENCES, AUTOMATION_ACTION_RETRY_PAGE_DATA, AUTOMATION_ACTION_SET_VIEW, AUTOMATION_ACTION_TOGGLE_REGISTRY_OVERLAY } from '@features/automation/public.ts';
import { formatAutomationViewLabel } from '@pages/automation/formatting/service.ts';

interface RenderAutomationPageDependencies {
    getIconSync: (icon: IconName, options?: IconOptions) => TrustedHtml;
}

const renderAutomationPageView = (dependencies: RenderAutomationPageDependencies): TrustedHtml => {
    const prevLabel = i18n.t('automation.toolbar.previous');
    const nextLabel = i18n.t('automation.toolbar.next');
    const todayLabel = i18n.t('automation.toolbar.today');
    const createLabel = i18n.t('automation.toolbar.create');
    const registryOverlayToggleLabel = i18n.t('automation.toolbar.showRegistry');
    const calendarSettingsLabel = i18n.t('automation.toolbar.calendarSettings');
    const moreActionsLabel = i18n.t('header.actions.moreActions');
    const retryLabel = i18n.t('common.retry');
    const splitterLabel = i18n.t('automation.toolbar.resizePanes');

    const monthLabel = formatAutomationViewLabel('month');

    const iconPrev = renderIconSlot(dependencies.getIconSync('chevron-up', { size: 16, strokeWidth: 2 }));
    const iconNext = renderIconSlot(dependencies.getIconSync('chevron-down', { size: 16, strokeWidth: 2 }));
    const iconAdd = renderIconSlot(dependencies.getIconSync('add', { size: 16, strokeWidth: 1.8 }));
    const iconSettings = renderIconSlot(dependencies.getIconSync('model-config', { size: 16, strokeWidth: 1.5 }));
    const iconMore = renderIconSlot(dependencies.getIconSync('ellipsis', { size: 20, strokeWidth: 1.5 }));
    const iconRefresh = renderIconSlot(dependencies.getIconSync('refresh', { size: 16, strokeWidth: 1.8 }));
    const iconRegistryOverlay = renderIconSlot(dependencies.getIconSync('panel-hidden', { size: 16, strokeWidth: 1.5 }));
    const viewOptions = [
        { value: 'month', label: monthLabel, controls: 'automation-calendar-root' },
        { value: 'week', label: formatAutomationViewLabel('week'), controls: 'automation-calendar-root' },
        { value: 'day', label: formatAutomationViewLabel('day'), controls: 'automation-calendar-root' }
    ];
    const viewLabel = i18n.t('common.view');
    const viewToggle = renderSegmentedControl({
        id: 'automation-view-toggle',
        menuOrder: 20,
        className: 'automation-view-toggle',
        name: 'automation-view',
        label: viewLabel,
        action: AUTOMATION_ACTION_SET_VIEW,
        role: 'tablist',
        selectedValue: 'month',
        options: viewOptions
    });
    const viewChoice = toTrustedUiHtml(
        renderDropdownSelectControl({
            shellClassName: 'command-menu-view-mode',
            shellAttributes: { 'data-page-actions-menu-order': 20, 'data-command-menu-group': 'view' },
            selectMarkup: uiHtml`<select id="automation-view-choice" class="page-header-filter-select" data-action="${uiAttr(AUTOMATION_ACTION_SET_VIEW)}" data-command-menu-icon="calendar" aria-label="${uiAttr(viewLabel)}" aria-controls="automation-calendar-root">${joinUiHtml(viewOptions.map(({ value, label }) => uiHtml`<option value="${uiAttr(value)}">${label}</option>`))}</select>`.html
        })
    );

    const preferencesCorruptTitle = i18n.t('automation.preferencesCorrupt.title');
    const preferencesCorruptMessage = i18n.t('automation.preferencesCorrupt.message');
    const preferencesCorruptReset = i18n.t('automation.preferencesCorrupt.reset');
    const loadingLabel = i18n.t('common.loading');

    return uiHtml`<div id="automation-root" class="automation-container" data-section="automation" data-page-transition-surface="true" role="region" aria-label="${uiAttr(i18n.t('pages.automation.title'))}">
        <div id="automation-preferences-corrupt-overlay" class="automation-blocking-overlay u-hidden" role="alertdialog" aria-modal="true" aria-labelledby="automation-preferences-corrupt-title">
            <div class="automation-blocking-card surface-card">
                <h2 id="automation-preferences-corrupt-title" class="automation-blocking-title">${uiText(preferencesCorruptTitle)}</h2>
                <p class="automation-blocking-message">${uiText(preferencesCorruptMessage)}</p>
                <button type="button" class="ui-button ui-variant-accent" data-action="${uiAttr(AUTOMATION_ACTION_RESET_PREFERENCES)}" aria-label="${uiAttr(preferencesCorruptReset)}" data-tooltip="${uiAttr(preferencesCorruptReset)}">${uiText(preferencesCorruptReset)}</button>
            </div>
        </div>
        <div id="automation-content-wrapper" class="automation-content-wrapper">
            <div class="automation-toolbar surface-card" data-pane-page-header>
                <div class="automation-toolbar-group automation-toolbar-group--navigation">
                    <button type="button" class="ui-button ui-icon-button ui-variant-neutral" data-action="${uiAttr(AUTOMATION_ACTION_NAV_PREVIOUS)}" aria-label="${uiAttr(prevLabel)}" data-tooltip="${uiAttr(prevLabel)}">${iconPrev}</button>
                    <button id="automation-today-button" type="button" class="ui-button ui-variant-neutral" data-action="${uiAttr(AUTOMATION_ACTION_NAV_TODAY)}" aria-label="${uiAttr(todayLabel)}" data-tooltip="${uiAttr(todayLabel)}">${uiText(todayLabel)}</button>
                    <button type="button" class="ui-button ui-icon-button ui-variant-neutral" data-action="${uiAttr(AUTOMATION_ACTION_NAV_NEXT)}" aria-label="${uiAttr(nextLabel)}" data-tooltip="${uiAttr(nextLabel)}">${iconNext}</button>
                    <div id="automation-range-title" class="automation-range-title u-hidden"></div>
                </div>
                <div class="automation-toolbar-group automation-toolbar-group--actions">
                    <button id="automation-registry-overlay-toggle" type="button" class="ui-icon-button automation-registry-overlay-toggle" data-action="${uiAttr(AUTOMATION_ACTION_TOGGLE_REGISTRY_OVERLAY)}" aria-label="${uiAttr(registryOverlayToggleLabel)}" data-tooltip="${uiAttr(registryOverlayToggleLabel)}">${iconRegistryOverlay}</button>
                    <div class="page-actions automation-toolbar-overflow">
                        <button type="button" class="ui-icon-button page-actions__trigger automation-toolbar-overflow-trigger" aria-label="${uiAttr(moreActionsLabel)}" data-tooltip="${uiAttr(moreActionsLabel)}" aria-haspopup="true" aria-expanded="false">${iconMore}</button>
                        <div class="page-actions__menu page-actions__menu--split automation-toolbar-overflow-menu" role="toolbar">
                            ${viewToggle}
                            ${viewChoice}
                            <div class="automation-view-cycle" data-page-actions-menu-order="20">
                                <button id="automation-view-cycle-button" type="button" class="ui-button page-actions__item ui-variant-neutral automation-view-cycle-button" data-action="${uiAttr(AUTOMATION_ACTION_CYCLE_VIEW)}" data-page-actions-menu-keep-open="true" aria-label="${uiAttr(monthLabel)}" data-tooltip="${uiAttr(monthLabel)}">${dependencies.getIconSync('calendar', { size: 16 })}<span data-button-text>${uiText(monthLabel)}</span></button>
                            </div>
                            <button data-page-actions-menu-order="30" id="automation-calendar-settings-button" type="button" class="ui-button page-actions__item ui-variant-neutral automation-toolbar-action-button automation-toolbar-action-button--settings" data-action="${uiAttr(AUTOMATION_ACTION_OPEN_CALENDAR_SETTINGS_MODAL)}" aria-label="${uiAttr(calendarSettingsLabel)}" data-tooltip="${uiAttr(calendarSettingsLabel)}">${iconSettings}<span class="automation-toolbar-button-label" data-button-text>${uiText(calendarSettingsLabel)}</span></button>
                            <button data-page-actions-menu-order="10" id="automation-create-button" type="button" class="ui-button page-actions__item ui-variant-accent automation-create-button" data-action="${uiAttr(AUTOMATION_ACTION_OPEN_CREATE_MODAL)}" aria-label="${uiAttr(createLabel)}" data-tooltip="${uiAttr(createLabel)}">${iconAdd}<span class="automation-create-button-label" data-button-text>${uiText(createLabel)}</span></button>
                        </div>
                    </div>
                </div>
            </div>
            <div class="automation-split">
                <section class="automation-pane ui-pane-content automation-pane--calendar">
                            <div class="automation-surface ui-pane-surface surface-card">
                        <div class="automation-surface-body ui-pane-surface-body">
                            <div id="automation-data-recovery" data-presence data-presence-atomic class="form-disclaimer form-disclaimer-error u-flex u-flex-wrap u-items-center u-justify-between u-gap-3 u-hidden" role="status" data-presence-atomic>
                                <span id="automation-data-recovery-message"></span>
                                <button id="automation-data-retry-button" type="button" class="ui-button ui-variant-neutral" data-action="${uiAttr(AUTOMATION_ACTION_RETRY_PAGE_DATA)}" aria-label="${uiAttr(retryLabel)}" data-tooltip="${uiAttr(retryLabel)}">${iconRefresh}${uiText(retryLabel)}</button>
                            </div>
                            <div id="automation-calendar-root" class="automation-calendar-root" data-presence-suspended>
                                <div class="loading-container automation-calendar-loading">
                                    <div class="loading-spinner" aria-hidden="true"></div>
                                    <span class="loading-text">${uiText(loadingLabel)}</span>
                                </div>
                                <div class="automation-calendar-scroll ui-recessed-surface" data-automation-scroll="calendar">
                                    <div class="automation-calendar-stream" data-automation-calendar-stage="true"></div>
                                </div>
                            </div>
                        </div>
                    </div>
                </section>
                <div id="automation-splitter" class="automation-splitter" role="separator" aria-orientation="vertical" aria-controls="automation-calendar-root" tabindex="0" aria-label="${uiAttr(splitterLabel)}"></div>
                <aside class="automation-pane ui-pane-content automation-pane--registry">
                    <div class="automation-surface ui-pane-surface surface-card automation-registry">
                        <div class="automation-surface-body ui-pane-surface-body">
                            <div id="automation-registry-root" class="automation-registry-root" data-presence-suspended>
                                <div id="automation-registry-scroll" class="automation-registry-scroll">
                                    <div id="automation-automations-root" class="automation-automations-root"></div>
                                    <div id="automation-window-runs-root" class="automation-window-runs-root"></div>
                                </div>
                            </div>
                        </div>
                    </div>
                </aside>
            </div>
        </div>
    </div>`;
};
export { renderAutomationPageView };
