/* SoAI - Settings page control layer theme manager adapters [frontend/assets/ts/pages/settings/controllers/thememanager/adapters.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getAuthManager } from '@core/auth/public.ts';
import { renderLabelAttributes } from '@core/security/public.ts';
import { uiAttr, uiHtml } from '@core/security/uiHtml.ts';
import { i18n } from '@core/i18n/index.ts';
import { getAccessibleLandingPages, resolveDefaultAuthenticatedRoute } from '@core/routing/router/authRouteTarget.ts';
import { createSettingsUiPreferenceFieldKey } from '@core/settings/settingsFieldKeys.ts';
import { renderSelectControl, renderSettingItem, renderSettingsGroup, renderSettingsSubgroup, renderToggleControl } from '@core/settings/settingsMarkup.ts';
import { UI_IDS } from '@features/settings/public.ts';
import type { ThemeViewContext } from '@pages/settings/controllers/thememanager/contracts.ts';
import { requireUiPrefsNullableString } from '@pages/settings/controllers/uiprefs/guards.ts';

const renderSidebarCustomizationSettingItem = (): string => {
    const buttonLabel = i18n.t('settings.sidebar.customization.edit');
    return renderSettingItem({
        label: i18n.t('settings.sidebar.customization.label'),
        help: i18n.t('settings.sidebar.customization.description'),
        control: uiHtml`<button type="button" id="${uiAttr(UI_IDS.SIDEBAR_EDIT_BTN)}" class="ui-button ui-variant-warning" data-text-fade data-presence-morph aria-expanded="false" aria-controls="${uiAttr(UI_IDS.SIDEBAR_CHECKBOXES_CONTAINER)}" ${renderLabelAttributes(buttonLabel)}>${buttonLabel}</button>`.html,
        footer: `<div id="${UI_IDS.SIDEBAR_CHECKBOXES_CONTAINER}" class="sidebar-page-list" data-presence data-presence-atomic hidden></div>`
    });
};

const renderDefaultPageSettingItem = ({ host, grantedActions }: ThemeViewContext): string => {
    const pages = getAccessibleLandingPages(getAuthManager(), grantedActions);
    const effectivePage = resolveDefaultAuthenticatedRoute(requireUiPrefsNullableString(host.uiPrefs.get('defaultPage'), 'uiPrefs.defaultPage'), pages);
    const options = pages.map((page) => {
        if (!page.sidebar?.getLabel) throw new Error(`Sidebar item "${page.id}" is missing getLabel`);
        return { value: page.id, label: page.sidebar.getLabel() };
    });
    return renderSettingItem({
        label: i18n.t('settings.sidebar.defaultPage.label'),
        help: i18n.t('settings.sidebar.defaultPage.help'),
        fieldKey: createSettingsUiPreferenceFieldKey('defaultPage'),
        control: renderSelectControl({
            id: 'default-page-select',
            options,
            selected: effectivePage.id
        })
    });
};

const renderSidebarSubgroup = (context: ThemeViewContext): string => {
    const { host, getPreferenceStateLabels } = context;
    return renderSettingsSubgroup({
        title: i18n.t('settings.sidebar.customization.sectionTitle'),
        description: i18n.t('settings.sidebar.customization.description'),
        content: renderSettingsGroup([
            renderSidebarCustomizationSettingItem(),
            renderDefaultPageSettingItem(context),
            renderSettingItem({
                label: i18n.t('settings.sidebar.statusIndicator.label'),
                help: i18n.t('settings.sidebar.statusIndicator.help'),
                fieldKey: createSettingsUiPreferenceFieldKey('showMainStatusIndicator'),
                control: renderToggleControl({
                    id: 'sidebar-status-indicator-toggle',
                    checked: host.storage.getShowMainStatusIndicator(),
                    labels: getPreferenceStateLabels()
                })
            })
        ])
    });
};

const renderLayoutsSubgroup = ({ host, getPreferenceStateLabels }: ThemeViewContext): string => {
    return renderSettingsSubgroup({
        title: i18n.t('settings.layouts.sectionTitle'),
        description: i18n.t('settings.layouts.description'),
        content: renderSettingsGroup([
            renderSettingItem({
                label: i18n.t('settings.layouts.lock.label'),
                help: i18n.t('settings.layouts.lock.help'),
                fieldKey: createSettingsUiPreferenceFieldKey('dashboardLocked'),
                control: renderToggleControl({
                    id: 'dashboard-lock-toggle',
                    checked: host.storage.getDashboardLocked(),
                    labels: getPreferenceStateLabels()
                })
            })
        ])
    });
};

const renderSecondaryThemeSubgroups = (context: ThemeViewContext): string[] => {
    return [renderSidebarSubgroup(context), renderLayoutsSubgroup(context)];
};

export { renderSecondaryThemeSubgroups };
