/* SoAI - Settings page effects widget [frontend/assets/ts/pages/settings/controllers/thememanager/effectsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { createSettingsUiPreferenceFieldKey } from '@core/settings/settingsFieldKeys.ts';
import { renderSelectControl, renderSettingItem, renderSettingsGroup, renderSettingsSubgroup, renderToggleControl } from '@core/settings/settingsMarkup.ts';
import { INTERFACE_FONT_IDS, type InterfaceFontId } from '@core/theme/interfaceFont.ts';
import { isUiFontId, uiFontLabel } from '@core/ui/fontCatalog.ts';
import type { ThemeViewContext } from '@pages/settings/controllers/thememanager/contracts.ts';
import { requireUiPrefsAnimation, requireUiPrefsAnimationSpeed, requireUiPrefsBoolean, requireUiPrefsInterfaceFont } from '@pages/settings/controllers/uiprefs/guards.ts';

const resolveInterfaceFontLabel = (id: InterfaceFontId): string => (isUiFontId(id) ? uiFontLabel(id) : i18n.t('settings.effects.interfaceFont.systemUi'));

const readEffectToggles = (host: ThemeViewContext['host']): { reduceMotions: boolean; transparencyEnabled: boolean; glassEnabled: boolean } => {
    const reduceMotions = requireUiPrefsBoolean(host.uiPrefs.get('reduceMotions'), 'uiPrefs.reduceMotions');
    const transparencyEnabled = requireUiPrefsBoolean(host.uiPrefs.get('transparencyEnabled'), 'uiPrefs.transparencyEnabled');
    const glassEnabled = requireUiPrefsBoolean(host.uiPrefs.get('glassEnabled'), 'uiPrefs.glassEnabled');
    return { reduceMotions, transparencyEnabled, glassEnabled: transparencyEnabled && glassEnabled };
};

const renderEffectsSubgroup = (context: ThemeViewContext): string => {
    const { host, getPreferenceStateLabels } = context;
    const { reduceMotions, transparencyEnabled, glassEnabled } = readEffectToggles(host);
    const interfaceFontValue = requireUiPrefsInterfaceFont(host.uiPrefs.get('interfaceFont'));
    const headerAutoHideValue = requireUiPrefsBoolean(host.uiPrefs.get('headerAutoHide'), 'uiPrefs.headerAutoHide');
    const showScrollToTopButtonValue = requireUiPrefsBoolean(host.uiPrefs.get('showScrollToTopButton'), 'uiPrefs.showScrollToTopButton');
    const pageAnimationValue = requireUiPrefsAnimation(host.uiPrefs.get('pageAnimation'), 'uiPrefs.pageAnimation');
    const modalAnimationValue = requireUiPrefsAnimation(host.uiPrefs.get('modalAnimation'), 'uiPrefs.modalAnimation');
    const notificationAnimationValue = requireUiPrefsAnimation(host.uiPrefs.get('notificationAnimation'), 'uiPrefs.notificationAnimation');
    const animationSpeedValue = requireUiPrefsAnimationSpeed(host.uiPrefs.get('animationSpeed'));
    const preferenceLabels = getPreferenceStateLabels();
    const animationOptions = [
        { value: 'fade', label: i18n.t('settings.effects.animations.options.fade') },
        { value: 'slide', label: i18n.t('settings.effects.animations.options.slide') },
        { value: 'scale', label: i18n.t('settings.effects.animations.options.scale') },
        { value: 'zoom', label: i18n.t('settings.effects.animations.options.zoom') },
        { value: 'lateral', label: i18n.t('settings.effects.animations.options.lateral') }
    ];
    const animationSpeedOptions = [
        { value: 'normal', label: i18n.t('settings.effects.animations.speedOptions.normal') },
        { value: 'fast', label: i18n.t('settings.effects.animations.speedOptions.fast') }
    ];

    return renderSettingsSubgroup({
        title: i18n.t('settings.effects.subgroupTitle'),
        description: i18n.t('settings.effects.subgroupDescription'),
        content: renderSettingsGroup([
            renderSettingItem({
                label: i18n.t('settings.effects.disableAnimations.label'),
                help: i18n.t('settings.effects.disableAnimations.help'),
                fieldKey: createSettingsUiPreferenceFieldKey('reduceMotions'),
                control: renderToggleControl({
                    id: 'disable-animations-toggle',
                    checked: reduceMotions,
                    labels: preferenceLabels
                })
            }),
            renderSettingItem({
                label: i18n.t('settings.effects.header.autoHide.label'),
                help: i18n.t('settings.effects.header.autoHide.help'),
                fieldKey: createSettingsUiPreferenceFieldKey('headerAutoHide'),
                control: renderToggleControl({
                    id: 'header-auto-hide-toggle',
                    checked: headerAutoHideValue,
                    labels: preferenceLabels
                })
            }),
            renderSettingItem({
                label: i18n.t('settings.effects.glassEffects.label'),
                help: i18n.t('settings.effects.glassEffects.help'),
                fieldKey: createSettingsUiPreferenceFieldKey('glassEnabled'),
                control: renderToggleControl({
                    id: 'glass-effects-toggle',
                    checked: glassEnabled,
                    disabled: !transparencyEnabled,
                    labels: preferenceLabels
                })
            }),
            renderSettingItem({
                label: i18n.t('settings.effects.transparencyEffects.label'),
                help: i18n.t('settings.effects.transparencyEffects.help'),
                fieldKey: createSettingsUiPreferenceFieldKey('transparencyEnabled'),
                control: renderToggleControl({
                    id: 'transparency-effects-toggle',
                    checked: transparencyEnabled,
                    labels: preferenceLabels
                })
            }),
            renderSettingItem({
                label: i18n.t('settings.effects.interfaceFont.label'),
                help: i18n.t('settings.effects.interfaceFont.help'),
                fieldKey: createSettingsUiPreferenceFieldKey('interfaceFont'),
                control: renderSelectControl({
                    id: 'interface-font-select',
                    options: INTERFACE_FONT_IDS.map((id) => ({ value: id, label: resolveInterfaceFontLabel(id) })),
                    selected: interfaceFontValue
                })
            }),
            renderSettingItem({
                label: i18n.t('settings.effects.scrollToTopButton.label'),
                help: i18n.t('settings.effects.scrollToTopButton.help'),
                fieldKey: createSettingsUiPreferenceFieldKey('showScrollToTopButton'),
                control: renderToggleControl({
                    id: 'scroll-to-top-button-toggle',
                    checked: showScrollToTopButtonValue,
                    labels: preferenceLabels
                })
            }),
            `<div id="animation-options-panel" class="settings-group animation-options-grid${reduceMotions ? ' u-hidden' : ''}">
                    ${renderSettingItem({
                        label: i18n.t('settings.effects.animations.pageTransition.label'),
                        help: i18n.t('settings.effects.animations.pageTransition.help'),
                        fieldKey: createSettingsUiPreferenceFieldKey('pageAnimation'),
                        control: renderSelectControl({
                            id: 'page-animation-select',
                            options: animationOptions,
                            selected: pageAnimationValue
                        })
                    })}
                    ${renderSettingItem({
                        label: i18n.t('settings.effects.animations.modalAnimation.label'),
                        help: i18n.t('settings.effects.animations.modalAnimation.help'),
                        fieldKey: createSettingsUiPreferenceFieldKey('modalAnimation'),
                        control: renderSelectControl({
                            id: 'modal-animation-select',
                            options: animationOptions,
                            selected: modalAnimationValue
                        })
                    })}
                    ${renderSettingItem({
                        label: i18n.t('settings.effects.animations.notificationAnimation.label'),
                        help: i18n.t('settings.effects.animations.notificationAnimation.help'),
                        fieldKey: createSettingsUiPreferenceFieldKey('notificationAnimation'),
                        control: renderSelectControl({
                            id: 'notification-animation-select',
                            options: animationOptions,
                            selected: notificationAnimationValue
                        })
                    })}
                    ${renderSettingItem({
                        label: i18n.t('settings.effects.animations.speed.label'),
                        help: i18n.t('settings.effects.animations.speed.help'),
                        fieldKey: createSettingsUiPreferenceFieldKey('animationSpeed'),
                        control: renderSelectControl({
                            id: 'animation-speed-select',
                            options: animationSpeedOptions,
                            selected: animationSpeedValue
                        })
                    })}
            </div>`
        ])
    });
};

export { readEffectToggles, renderEffectsSubgroup };
