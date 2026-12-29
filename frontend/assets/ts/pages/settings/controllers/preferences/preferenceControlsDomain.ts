/* SoAI - Native Settings preference control binding and incremental projection [frontend/assets/ts/pages/settings/controllers/preferences/preferenceControlsDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import { getWindow } from '@core/environment/public.ts';
import { SCREEN_WAKE_AVAILABILITY_CHANGED } from '@core/environment/screenWakeLock.ts';
import { desktopPermission, DESKTOP_PERMISSION_CHANGED, requestDesktopPermission } from '@core/notifications/desktopPermission.ts';
import { i18n } from '@core/i18n/index.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { requireClosestElement } from '@core/dom/attributes.ts';
import { readFiniteInputValueOrNull } from '@core/dom/formValues.ts';
import { narrowInput, narrowSelect } from '@core/dom/narrowElement.ts';
import { setSelectValueAndSyncDefault } from '@core/dom/selectSelection.ts';
import { isDateFormatPreference, isMeasurementUnitsPreference, isRegionalLocalePreference } from '@core/localization/public.ts';
import { setSettingItemApplicable } from '@core/settings/settingItemApplicability.ts';
import type { UiPreferenceKey } from '@core/settings/settingsFieldKeys.ts';
import { updateToggleLabel } from '@core/toggleSwitch.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { syncFlagSelect } from '@core/ui/dropdown/flagSelect.ts';
import { UI_IDS } from '@features/settings/public.ts';
import { createPreferenceSliderDefinitions } from '@pages/settings/controllers/preferences/preferenceSlidersDomain.ts';
import { createPreferenceToggleDefinitions, type PreferenceToggleDefinition } from '@pages/settings/controllers/preferences/toggles.ts';
import type { PreferencesManagerHost } from '@pages/settings/controllers/preferences/types.ts';
import { requireFirstDayOfWeek, requireUiPrefsClockFormat, requireUiPrefsDateFormat, requireUiPrefsLanguage, requireUiPrefsMeasurementUnits, requireUiPrefsRegionalLocale } from '@pages/settings/controllers/uiprefs/guards.ts';

class PreferenceControls {
    readonly #permission = new SequenceToken();
    readonly #host: PreferencesManagerHost;
    readonly #synchronizers: Array<() => void> = [];
    readonly #disposers: Array<() => void> = [];

    constructor(host: PreferencesManagerHost) {
        this.#host = host;
    }

    setupEventListeners(): void {
        this.dispose();
        const currentLanguage = requireUiPrefsLanguage(this.#host.getUiPrefValue('language'));
        const currentClockFormat = requireUiPrefsClockFormat(this.#host.getUiPrefValue('clockFormat'));
        const currentRegionalLocale = requireUiPrefsRegionalLocale(this.#host.getUiPrefValue('regionalLocale'));
        const currentDateFormat = requireUiPrefsDateFormat(this.#host.getUiPrefValue('dateFormat'));
        const currentMeasurementUnits = requireUiPrefsMeasurementUnits(this.#host.getUiPrefValue('measurementUnits'));

        this.#bindSelect('language-select', 'Language select', 'language', (value) => value || currentLanguage);
        this.#bindSelect('clock-format-select', 'Clock format select', 'clockFormat', (value) => (value === '12h' || value === '24h' ? value : currentClockFormat));
        this.#bindSelect(UI_IDS.REGIONAL_LOCALE_SELECT, 'Regional locale select', 'regionalLocale', (value) => (isRegionalLocalePreference(value) ? value : currentRegionalLocale));
        this.#bindSelect(UI_IDS.FIRST_DAY_SELECT, 'First day select', 'firstDayOfWeek', requireFirstDayOfWeek);
        this.#bindSelect(UI_IDS.DATE_FORMAT_SELECT, 'Date format select', 'dateFormat', (value) => (isDateFormatPreference(value) ? value : currentDateFormat));
        this.#bindSelect(UI_IDS.MEASUREMENT_UNITS_SELECT, 'Measurement units select', 'measurementUnits', (value) => (isMeasurementUnitsPreference(value) ? value : currentMeasurementUnits));
        this.#bindPreferenceSliders();
        this.#bindPreferenceToggles();
    }

    sync(): void {
        for (const synchronize of this.#synchronizers) synchronize();
        this.#host.filterSettings();
    }

    cancelPermission(): void {
        this.#permission.invalidate();
    }

    dispose(): void {
        this.cancelPermission();
        this.#synchronizers.length = 0;
        const disposers = this.#disposers.splice(0);
        const failures: Error[] = [];
        for (const dispose of disposers) runCleanupStepCollectingFailure(dispose, failures);
        throwCollectedCleanupFailures(failures);
    }

    #bindSelect(id: string, label: string, key: UiPreferenceKey, normalize: (value: string) => string): void {
        const selectCandidate = this.#host.pageDom.optional(id);
        if (!selectCandidate) {
            return;
        }
        const select = narrowSelect(selectCandidate, label);
        this.#synchronizers.push(() => {
            const value = this.#host.getUiPrefValue(key);
            if (typeof value !== 'string') throw new TypeError(`uiPrefs.${key} must be a string`);
            if (select.value !== value) setSelectValueAndSyncDefault(select, value);
            if (id === 'language-select') syncFlagSelect(select);
        });
        if (id === 'language-select') syncFlagSelect(select);
        const dispose = this.#host.pageResources.on(select, 'change', (event: Event) => {
            const target = event.target;
            if (!(target instanceof HTMLSelectElement)) {
                return;
            }
            if (id === 'language-select') syncFlagSelect(target);
            this.#host.setUiPrefValue(key, normalize(target.value));
        });
        this.#disposers.push(dispose);
    }

    #bindPreferenceSliders(): void {
        for (const sliderDefinition of createPreferenceSliderDefinitions(this.#host)) {
            const sliderCandidate = this.#host.pageDom.optional(sliderDefinition.id);
            if (!sliderCandidate) {
                continue;
            }
            const slider = narrowInput(sliderCandidate, `Preference slider "${sliderDefinition.id}"`);
            const valueDisplay = this.#host.pageDom.optional(sliderDefinition.valueId);
            const synchronize = (): void => {
                const value = sliderDefinition.getValue();
                if (slider.value !== String(value)) slider.value = String(value);
                if (sliderDefinition.isDisabled) {
                    const disabled = sliderDefinition.isDisabled();
                    if (disabled && slider.matches(':focus')) this.#host.pageDom.requireHTMLElement(UI_IDS.SOUND_EFFECTS_TOGGLE).focus();
                    setControlDisabledState(slider, disabled);
                    this.#setApplicable(slider, !disabled);
                    slider.setAttribute('aria-valuetext', sliderDefinition.formatValue(value));
                }
                if (valueDisplay) this.#host.pageDom.updateText(valueDisplay, sliderDefinition.formatValue(value));
            };
            this.#synchronizers.push(synchronize);
            const dispose = this.#host.pageResources.on(slider, 'input', () => {
                if (slider.disabled) return;
                const rawValue = readFiniteInputValueOrNull(slider);
                if (rawValue === null) {
                    return;
                }
                sliderDefinition.setValue(rawValue);
                synchronize();
            });
            this.#disposers.push(dispose);
        }
    }

    #bindPreferenceToggles(): void {
        for (const toggleConfig of createPreferenceToggleDefinitions(this.#host)) {
            const elementCandidate = this.#host.pageDom.optional(toggleConfig.id);
            if (!elementCandidate) {
                continue;
            }
            const element = narrowInput(elementCandidate, `Preference toggle "${toggleConfig.id}"`);
            const desktop = toggleConfig.uiPrefKey === 'desktopNotificationsEnabled';
            const capability = desktop || toggleConfig.uiPrefKey === 'keepScreenAwakeEnabled';
            const help = capability ? this.#host.pageDom.optional('.setting-help', requireClosestElement(element, '.setting-item', element.id)) : null;
            const synchronize = (): void => {
                if (help instanceof HTMLElement) this.#host.pageDom.updateText(help, toggleConfig.getHelp());
                const checked = toggleConfig.getValue();
                element.checked = checked;
                const disabled = toggleConfig.isDisabled();
                setControlDisabledState(element, disabled);
                if (toggleConfig.uiPrefKey === 'clockSecondsEnabled') this.#setApplicable(element, !disabled);
                updateToggleLabel(element, { checked });
            };
            this.#synchronizers.push(synchronize);
            if (help instanceof HTMLElement) {
                help.id = `${element.id}-help`;
                element.setAttribute('aria-describedby', help.id);
                this.#disposers.push(this.#host.pageResources.on(getWindow(), desktop ? DESKTOP_PERMISSION_CHANGED : SCREEN_WAKE_AVAILABILITY_CHANGED, synchronize));
                if (desktop) this.#disposers.push(this.#host.pageResources.on(getWindow(), 'focus', synchronize));
            }
            const disposeToggle = this.#host.pageResources.on(element, 'change', (event: Event) => {
                const target = event.target;
                if (!(target instanceof HTMLInputElement)) {
                    return;
                }

                const isEnabled = target.checked;
                if (desktop) this.cancelPermission();
                if (desktop && isEnabled && desktopPermission() !== 'granted') {
                    synchronize();
                    if (desktopPermission() === 'default' && help instanceof HTMLElement) terminateHandledPromise(this.#enableDesktop(element, toggleConfig, help, synchronize));
                    return;
                }
                toggleConfig.setValue(isEnabled);
                if (toggleConfig.uiPrefKey === 'headerClockEnabled' || toggleConfig.uiPrefKey === 'soundEffects') this.sync();
                else synchronize();
            });
            this.#disposers.push(disposeToggle);
        }
        this.sync();
    }

    #setApplicable(input: HTMLInputElement, applicable: boolean): void {
        const item = requireClosestElement(input, '.setting-item', input.id);
        if (!(item instanceof HTMLElement)) throw new TypeError('Expected preference setting item');
        setSettingItemApplicable(item, applicable);
    }

    async #enableDesktop(input: HTMLInputElement, toggle: PreferenceToggleDefinition, help: HTMLElement, synchronize: () => void): Promise<void> {
        const token = this.#permission.next();
        const owner = this.#host.getCurrentUserId();
        let result: NotificationPermission;
        try {
            result = await requestDesktopPermission();
        } catch {
            result = 'denied';
        }
        if (!this.#permission.isActive(token) || this.#host.isDestroyed() || owner === null || owner !== this.#host.getCurrentUserId() || !input.isConnected) return;
        if (result === 'granted' && desktopPermission() === 'granted') toggle.setValue(true);
        synchronize();
        if (result !== 'granted') this.#host.pageDom.updateText(help, result === 'default' ? i18n.t('settings.preferences.behavior.dismissed') : i18n.t('settings.preferences.behavior.blocked'));
    }
}

export { PreferenceControls };
