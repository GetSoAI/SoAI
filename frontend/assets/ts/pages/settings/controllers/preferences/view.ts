/* SoAI - Settings page preferences rendering [frontend/assets/ts/pages/settings/controllers/preferences/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { FirstDayOfWeek } from '@core/time/localCalendar.ts';
import { renderSettingsTitlebarRefreshButton } from '@core/settings/titlebarActions.ts';
import { i18n } from '@core/i18n/index.ts';
import type { DateFormatPreference, MeasurementUnitsPreference, RegionalLocalePreference } from '@core/localization/public.ts';
import { createSettingsManualFieldKey, createSettingsUiPreferenceFieldKey, type UiPreferenceKey } from '@core/settings/settingsFieldKeys.ts';
import { renderSection, renderSelectControl, renderSettingItem, renderSettingsGroup, renderSettingsSubgroup, renderSliderControl, renderToggleControl } from '@core/settings/settingsMarkup.ts';
import type { ToggleLabelState } from '@core/toggleSwitch.ts';
import { SETTINGS_ACTION_REFRESH_OCR } from '@pages/settings/actions.ts';
import { UI_IDS } from '@features/settings/public.ts';
import type { PreferenceSliderDefinition } from '@pages/settings/controllers/preferences/preferenceSlidersDomain.ts';

interface PreferencesSectionViewModel {
    firstDayOfWeek: FirstDayOfWeek;
    identityContent: string;
    speechContent: string;
    languageOptions: Array<{ value: string; label: string; countryCode: string | null }>;
    currentLanguage: string;
    ocrOptions: Array<{ value: string; label: string; countryCode: string | null; disabled: boolean }>;
    ocrLanguage: string;
    ocrReady: boolean;
    ocrAvailable: boolean;
    clockFormat: '12h' | '24h';
    regionalLocale: RegionalLocalePreference;
    dateFormat: DateFormatPreference;
    measurementUnits: MeasurementUnitsPreference;
    preferenceSliders: PreferenceSliderDefinition[];
    preferenceLabels: ToggleLabelState;
    preferenceToggles: Array<{ id: string; uiPrefKey: UiPreferenceKey; label: string; help: string; checked: boolean; disabled: boolean; itemClassName?: string | undefined }>;
}

const renderOcrLanguageControl = (options: PreferencesSectionViewModel['ocrOptions'], language: string, ready: boolean): string => {
    const select = renderSelectControl({ id: 'ocr-language-select', options, selected: language, disabled: !ready, flagPrefix: true });
    return ready ? select : `${select}${renderSettingsTitlebarRefreshButton({ action: SETTINGS_ACTION_REFRESH_OCR, label: i18n.t('common.refresh') })}`;
};

const renderPreferencesSection = ({ identityContent, speechContent, languageOptions, currentLanguage, ocrOptions, ocrLanguage, ocrReady, ocrAvailable, firstDayOfWeek, clockFormat, regionalLocale, dateFormat, measurementUnits, preferenceSliders, preferenceLabels, preferenceToggles }: PreferencesSectionViewModel): string => {
    const range = (key: UiPreferenceKey): string => {
        const slider = preferenceSliders.find((definition) => definition.uiPrefKey === key);
        if (!slider) throw new Error(`Missing slider ${key}`);
        const disabled = slider.isDisabled?.() === true;
        const value = slider.getValue();
        return renderSettingItem({
            controlId: slider.id,
            ...(slider.isDisabled ? { attributes: { hidden: disabled, 'data-presence': true, 'data-presence-atomic': true } } : {}),
            label: slider.getLabel(),
            help: slider.getHelp(),
            fieldKey: createSettingsUiPreferenceFieldKey(slider.uiPrefKey),
            control: renderSliderControl({ id: slider.id, disabled, valueId: slider.valueId, min: slider.min, max: slider.max, step: slider.step, value, valueLabel: slider.formatValue(value) })
        });
    };

    const toggle = (key: UiPreferenceKey): string => {
        const toggleConfig = preferenceToggles.find((definition) => definition.uiPrefKey === key);
        if (!toggleConfig) throw new Error(`Missing toggle ${key}`);
        return renderSettingItem({
            controlId: toggleConfig.id,
            label: toggleConfig.label,
            help: toggleConfig.help,
            ...(toggleConfig.itemClassName ? { className: toggleConfig.itemClassName } : {}),
            fieldKey: createSettingsUiPreferenceFieldKey(toggleConfig.uiPrefKey),
            control: renderToggleControl({
                id: toggleConfig.id,
                checked: toggleConfig.checked,
                disabled: toggleConfig.disabled,
                labels: preferenceLabels
            })
        });
    };

    const items = [
        renderSettingItem({
            label: i18n.t('settings.preferences.language.label'),
            help: i18n.t('settings.preferences.language.help'),
            fieldKey: createSettingsUiPreferenceFieldKey('language'),
            control: renderSelectControl({
                id: 'language-select',
                options: languageOptions,
                selected: currentLanguage,
                flagPrefix: true
            })
        }),
        renderSettingItem({
            label: i18n.t('settings.preferences.ocrLanguage.label'),
            help: ocrReady && ocrAvailable ? i18n.t('settings.preferences.ocrLanguage.help') : i18n.t('settings.preferences.ocrLanguage.unavailable'),
            fieldKey: createSettingsManualFieldKey('ocr-language'),
            control: renderOcrLanguageControl(ocrOptions, ocrLanguage, ocrReady)
        }),
        renderSettingItem({
            label: i18n.t('settings.preferences.regionalLocale.label'),
            help: i18n.t('settings.preferences.regionalLocale.help'),
            fieldKey: createSettingsUiPreferenceFieldKey('regionalLocale'),
            control: renderSelectControl({
                id: UI_IDS.REGIONAL_LOCALE_SELECT,
                options: [
                    { value: 'auto', label: i18n.t('settings.preferences.regionalLocale.auto') },
                    { value: 'browser', label: i18n.t('settings.preferences.regionalLocale.browser') },
                    { value: 'en-US', label: i18n.t('settings.preferences.regionalLocale.enUS') },
                    { value: 'en-GB', label: i18n.t('settings.preferences.regionalLocale.enGB') },
                    { value: 'it-IT', label: i18n.t('settings.preferences.regionalLocale.itIT') }
                ],
                selected: regionalLocale
            })
        }),
        renderSettingItem({
            label: i18n.t('settings.preferences.dateFormat.label'),
            help: i18n.t('settings.preferences.dateFormat.help'),
            fieldKey: createSettingsUiPreferenceFieldKey('dateFormat'),
            control: renderSelectControl({
                id: UI_IDS.DATE_FORMAT_SELECT,
                options: [
                    { value: 'auto', label: i18n.t('settings.preferences.dateFormat.auto') },
                    { value: 'us', label: i18n.t('settings.preferences.dateFormat.us') },
                    { value: 'eu', label: i18n.t('settings.preferences.dateFormat.eu') },
                    { value: 'iso', label: i18n.t('settings.preferences.dateFormat.iso') }
                ],
                selected: dateFormat
            })
        }),
        renderSettingItem({
            controlId: UI_IDS.FIRST_DAY_SELECT,
            label: i18n.t('automation.calendarSettings.fields.firstDayOfWeek'),
            fieldKey: createSettingsUiPreferenceFieldKey('firstDayOfWeek'),
            control: renderSelectControl({
                id: UI_IDS.FIRST_DAY_SELECT,
                options: [
                    { value: 'auto', label: i18n.t('automation.calendarSettings.options.firstDay.auto') },
                    { value: 'monday', label: i18n.t('automation.calendarSettings.options.firstDay.monday') },
                    { value: 'sunday', label: i18n.t('automation.calendarSettings.options.firstDay.sunday') },
                    { value: 'saturday', label: i18n.t('settings.preferences.behavior.saturday') }
                ],
                selected: firstDayOfWeek
            })
        }),
        renderSettingItem({
            label: i18n.t('settings.preferences.clockFormat.label'),
            help: i18n.t('settings.preferences.clockFormat.help'),
            fieldKey: createSettingsUiPreferenceFieldKey('clockFormat'),
            control: renderSelectControl({
                id: 'clock-format-select',
                options: [
                    { value: '12h', label: i18n.t('settings.preferences.clockFormat.12h') },
                    { value: '24h', label: i18n.t('settings.preferences.clockFormat.24h') }
                ],
                selected: clockFormat
            })
        }),
        toggle('headerClockEnabled'),
        toggle('clockSecondsEnabled'),
        renderSettingItem({
            label: i18n.t('settings.preferences.measurementUnits.label'),
            help: i18n.t('settings.preferences.measurementUnits.help'),
            fieldKey: createSettingsUiPreferenceFieldKey('measurementUnits'),
            control: renderSelectControl({
                id: UI_IDS.MEASUREMENT_UNITS_SELECT,
                options: [
                    { value: 'auto', label: i18n.t('settings.preferences.measurementUnits.auto') },
                    { value: 'metric', label: i18n.t('settings.preferences.measurementUnits.metric') },
                    { value: 'imperial', label: i18n.t('settings.preferences.measurementUnits.imperial') }
                ],
                selected: measurementUnits
            })
        }),
        range('interfaceScale'),
        toggle('liveStatusOverlayEnabled'),
        toggle('keepScreenAwakeEnabled')
    ];
    const notifications = [range('notificationDuration'), toggle('desktopNotificationsEnabled'), toggle('soundEffects'), range('notificationVolume')];

    return renderSection({
        title: i18n.t('settings.preferences.sectionTitle'),
        description: i18n.t('settings.preferences.description'),
        className: 'settings-section--preferences',
        content: `${identityContent}${renderSettingsSubgroup({
            title: i18n.t('settings.preferences.subgroupTitle'),
            description: i18n.t('settings.preferences.subgroupDescription'),
            content: renderSettingsGroup(items, { className: 'behavior-group' }) + renderSettingsGroup(notifications, { className: 'behavior-group' })
        })}${speechContent}`
    });
};

export { renderOcrLanguageControl, renderPreferencesSection };
