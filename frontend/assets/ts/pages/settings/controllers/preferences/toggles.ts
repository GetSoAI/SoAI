/* SoAI - Settings page toggles [frontend/assets/ts/pages/settings/controllers/preferences/toggles.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { screenWakeBlocked, screenWakeSupported } from '@core/environment/screenWakeLock.ts';
import { desktopPermission } from '@core/notifications/desktopPermission.ts';
import { i18n } from '@core/i18n/index.ts';
import { getPreferenceStateLabels, UI_IDS } from '@features/settings/public.ts';
import type { PreferencesManagerHost } from '@pages/settings/controllers/preferences/types.ts';
import type { UiPreferenceKey } from '@core/settings/settingsFieldKeys.ts';

interface PreferenceToggleDefinition {
    id: string;
    uiPrefKey: UiPreferenceKey;
    itemClassName?: string | undefined;
    getValue: () => boolean;
    setValue: (value: boolean) => void;
    isDisabled: () => boolean;
    getLabel: () => string;
    getHelp: () => string;
}

const capabilityHelp = (available: boolean): string => (available ? i18n.t('settings.preferences.behavior.local') : i18n.t('settings.preferences.behavior.unavailable'));

const SETTINGS_CLOCK_PREFERENCE_CLASS = 'settings-clock-preference';

const createPreferenceToggleDefinitions = (host: PreferencesManagerHost): PreferenceToggleDefinition[] => {
    return [
        {
            id: UI_IDS.HEADER_CLOCK_TOGGLE,
            uiPrefKey: 'headerClockEnabled',
            itemClassName: SETTINGS_CLOCK_PREFERENCE_CLASS,
            getValue: () => host.getUiPrefValue('headerClockEnabled') !== false,
            setValue: (value: boolean): void => {
                host.setUiPrefValue('headerClockEnabled', value);
                if (!value) {
                    host.setUiPrefValue('clockSecondsEnabled', false);
                }
            },
            isDisabled: (): boolean => false,
            getLabel: () => i18n.t('settings.preferences.headerClock.label'),
            getHelp: () => i18n.t('settings.preferences.headerClock.help')
        },
        {
            id: UI_IDS.CLOCK_SECONDS_TOGGLE,
            uiPrefKey: 'clockSecondsEnabled',
            itemClassName: SETTINGS_CLOCK_PREFERENCE_CLASS,
            getValue: () => host.getUiPrefValue('headerClockEnabled') !== false && host.getUiPrefValue('clockSecondsEnabled') === true,
            setValue: (value: boolean): void => {
                host.setUiPrefValue('clockSecondsEnabled', host.getUiPrefValue('headerClockEnabled') !== false && value);
            },
            isDisabled: () => host.getUiPrefValue('headerClockEnabled') === false,
            getLabel: () => i18n.t('settings.preferences.clockSeconds.label'),
            getHelp: () => i18n.t('settings.preferences.clockSeconds.help')
        },
        {
            id: UI_IDS.DESKTOP_NOTIFICATIONS_TOGGLE,
            uiPrefKey: 'desktopNotificationsEnabled',
            getValue: () => host.getUiPrefValue('desktopNotificationsEnabled') === true,
            setValue: (value) => host.setUiPrefValue('desktopNotificationsEnabled', value),
            isDisabled: () => {
                const permission = desktopPermission();
                return host.getUiPrefValue('desktopNotificationsEnabled') !== true && (permission === 'unavailable' || permission === 'pending');
            },
            getLabel: () => i18n.t('settings.preferences.behavior.desktop'),
            getHelp: () => {
                const permission = desktopPermission();
                const hint = i18n.t('settings.preferences.behavior.desktopHelp');
                if (permission === 'pending') return i18n.t('settings.preferences.behavior.pending');
                if (permission === 'denied' || (permission === 'default' && host.getUiPrefValue('desktopNotificationsEnabled') === true)) return `${hint} · ${i18n.t('settings.preferences.behavior.blocked')}`;
                return `${hint} · ${capabilityHelp(permission !== 'unavailable')}`;
            }
        },
        {
            id: UI_IDS.KEEP_SCREEN_AWAKE_TOGGLE,
            uiPrefKey: 'keepScreenAwakeEnabled',
            getValue: () => host.getUiPrefValue('keepScreenAwakeEnabled') === true,
            setValue: (value) => host.setUiPrefValue('keepScreenAwakeEnabled', value),
            isDisabled: () => host.getUiPrefValue('keepScreenAwakeEnabled') !== true && !screenWakeSupported(),
            getLabel: () => i18n.t('settings.preferences.behavior.awake'),
            getHelp: () => (screenWakeBlocked() ? i18n.t('settings.preferences.behavior.wakeBlocked') : capabilityHelp(screenWakeSupported()))
        },
        {
            id: UI_IDS.SOUND_EFFECTS_TOGGLE,
            uiPrefKey: 'soundEffects',
            getValue: () => host.getUiPrefValue('soundEffects') === true,
            setValue: (value: boolean): void => {
                host.setUiPrefValue('soundEffects', value);
            },
            isDisabled: (): boolean => false,
            getLabel: () => i18n.t('settings.preferences.sound.effects.label'),
            getHelp: () => i18n.t('settings.preferences.sound.effects.help')
        },
        {
            id: 'live-status-overlay-toggle',
            uiPrefKey: 'liveStatusOverlayEnabled',
            getValue: () => host.getUiPrefValue('liveStatusOverlayEnabled') === true,
            setValue: (value: boolean): void => {
                host.setUiPrefValue('liveStatusOverlayEnabled', value);
            },
            isDisabled: (): boolean => false,
            getLabel: () => i18n.t('settings.preferences.liveStatusOverlay.label'),
            getHelp: () => i18n.t('settings.preferences.liveStatusOverlay.help')
        }
    ];
};

export { createPreferenceToggleDefinitions, getPreferenceStateLabels };
export type { PreferenceToggleDefinition };
