/* SoAI - Settings page rendering [frontend/assets/ts/pages/settings/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderSegmentedControl } from '@core/ui/controls/segmentedcontrol/view.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import type { HeaderActionDefinition } from '@core/routing/pages/pagetypes/public.ts';

import { EMPTY_UI_HTML, uiAttr, uiHtml } from '@core/security/uiHtml.ts';
import { SETTINGS_ACTION_SAVE, SETTINGS_ACTION_TOGGLE_ADVANCED_MODE } from '@pages/settings/actions.ts';
import { UI_IDS } from '@features/settings/public.ts';
import type { SettingsViewDependencies } from '@pages/settings/types.ts';

const buildAdvancedToggle = (dependencies: SettingsViewDependencies): TrustedHtml => {
    return renderSegmentedControl({
        name: 'settings-mode',
        menuOrder: 30,
        role: 'radiogroup',
        label: i18n.t('settings.title'),
        action: SETTINGS_ACTION_TOGGLE_ADVANCED_MODE,
        selectedValue: dependencies.advancedMode ? 'advanced' : 'basic',
        variant: dependencies.advancedMode ? 'warning' : 'neutral',
        options: [
            { value: 'basic', label: i18n.t('settings.basicMode') },
            { value: 'advanced', id: UI_IDS.ADVANCED_TOGGLE_BTN, label: i18n.t('settings.advancedMode') }
        ]
    });
};

const buildHeaderActions = (dependencies: SettingsViewDependencies): HeaderActionDefinition[] => {
    const actions: HeaderActionDefinition[] = [];
    const saveIcon = dependencies.getIconSync('save', { size: 24, strokeWidth: 1.5 });

    if (dependencies.canAccessAdvanced) {
        actions.push({
            type: 'custom',
            html: buildAdvancedToggle(dependencies)
        });
    }

    actions.push({ type: 'search', attributes: { 'data-page-actions-menu-order': 20 } });
    const saveAriaLabel = i18n.t('settings.saveButtonAriaLabel');
    actions.push({
        type: 'custom',
        html: uiHtml`<button type="button" id="${uiAttr(UI_IDS.SAVE_BUTTON)}" data-action="${uiAttr(SETTINGS_ACTION_SAVE)}" class="ui-button ui-variant-accent save-btn page-actions__item u-hidden" data-presence data-page-actions-menu-order="10" disabled aria-label="${uiAttr(saveAriaLabel)}" data-tooltip="${uiAttr(saveAriaLabel)}">${saveIcon}<span data-button-text>${i18n.t('settings.saveButton')}</span></button>`
    });

    return actions;
};

export const renderSettingsPageView = (dependencies: SettingsViewDependencies): TrustedHtml => {
    const header = dependencies.generateStandardHeader({
        title: dependencies.advancedMode && dependencies.canAccessAdvanced ? i18n.t('settings.advancedTitle') : i18n.t('settings.title'),
        description: i18n.t('settings.description'),
        floating: true,
        contentAreaClass: 'settings-content',
        actions: buildHeaderActions(dependencies),
        tabs: { containerId: UI_IDS.TAB_CONTAINER, html: EMPTY_UI_HTML },
        ariaLabel: i18n.t('settings.ariaLabel')
    });
    const contentHtml = header.html.replace('<!-- Page content goes here -->', `<div id="${UI_IDS.CONTENT}" class="settings-panels"></div>`);
    return toTrustedUiHtml(contentHtml);
};
