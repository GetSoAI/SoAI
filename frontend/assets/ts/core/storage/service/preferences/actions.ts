/* SoAI - Shared storage preferences actions [frontend/assets/ts/core/storage/service/preferences/actions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isFirstDayOfWeek } from '@core/time/localCalendar.ts';
import { isNotificationVolume } from '@core/ui/sound/volume.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { normalizeModalStatesRecord } from '@core/storage/modalState.ts';
import { isChartColorModeType, isClockFormatType, isDateFormatPreference, isImageFitType, isInterfaceScalePercent, isMeasurementUnitsPreference, isRegionalLocalePreference } from '@core/storage/guards.ts';
import { normalizeStringArray } from '@core/storage/normalization.ts';
import { isDefaultWallpaperId } from '@core/theme/defaultWallpapers.ts';
import { isInterfaceFontId } from '@core/theme/interfaceFont.ts';
import { isJsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { isArray, isBoolean, isNumber, isString } from '@core/typeGuards.ts';
import type { PreferenceHandler, PreferenceHandlerContext } from '@core/storage/service/preferences/types.ts';

const createPreferenceHandlers = ({ core, delegates, setTheme, saveDashboardLayout }: PreferenceHandlerContext): Record<string, PreferenceHandler> => {
    const state = core.state;
    return {
        'theme': (value: JsonValue | null | undefined): boolean => {
            if (isString(value)) {
                setTheme(value);
                return true;
            }
            return false;
        },
        'accent_color': (value: JsonValue | null | undefined): boolean => {
            if (value === null || value === undefined || isString(value)) {
                delegates.setAccentColor(value === undefined ? null : value);
                return true;
            }
            return false;
        },
        'surface_color': (value: JsonValue | null | undefined): boolean => {
            if (value === null || value === undefined || isString(value)) {
                delegates.setSurfaceColor(value === undefined ? null : value);
                return true;
            }
            return false;
        },
        'prompt_enhancer_model': (value: JsonValue | null | undefined): boolean => {
            if (value === null || value === undefined || isString(value)) {
                delegates.setPromptEnhancerModel(value === undefined ? null : value);
                return true;
            }
            return false;
        },
        'dashboard_layout': (value: JsonValue | null | undefined): boolean => {
            saveDashboardLayout(isJsonObject(value) ? value : null);
            return true;
        },
        'interface_scale': (value: JsonValue | null | undefined): boolean => {
            if (isInterfaceScalePercent(value)) {
                delegates.setInterfaceScale(value);
                return true;
            }
            return false;
        },
        'interface_font': (value: JsonValue | null | undefined): boolean => {
            if (isInterfaceFontId(value)) {
                delegates.setInterfaceFont(value);
                return true;
            }
            return false;
        },
        'language': (value: JsonValue | null | undefined): boolean => {
            if (isString(value) && value.trim()) {
                delegates.setLanguage(value);
                return true;
            }
            return false;
        },
        'clock_format': (value: JsonValue | null | undefined): boolean => {
            if (isClockFormatType(value)) {
                delegates.setClockFormat(value);
                return true;
            }
            return false;
        },
        'regional_locale': (value: JsonValue | null | undefined): boolean => {
            if (isRegionalLocalePreference(value)) {
                delegates.setRegionalLocale(value);
                return true;
            }
            return false;
        },
        'date_format': (value: JsonValue | null | undefined): boolean => {
            if (isDateFormatPreference(value)) {
                delegates.setDateFormat(value);
                return true;
            }
            return false;
        },
        'measurement_units': (value: JsonValue | null | undefined): boolean => {
            if (isMeasurementUnitsPreference(value)) {
                delegates.setMeasurementUnits(value);
                return true;
            }
            return false;
        },
        'first_day_of_week': (value) => {
            if (!isFirstDayOfWeek(value)) return false;
            delegates.setFirstDayOfWeek(value);
            return true;
        },
        'notification_volume': (value) => {
            if (!isNotificationVolume(value)) return false;
            delegates.setNotificationVolume(value);
            return true;
        },
        'notification_duration': (value: JsonValue | null | undefined): boolean => {
            if (isNumber(value) && Number.isFinite(value)) {
                delegates.setNotificationDuration(value);
                return true;
            }
            return false;
        },
        'code_recognition_enabled': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setCodeRecognitionEnabled(value);
                return true;
            }
            return false;
        },
        'header_clock_enabled': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setClockPreferences(value, state.cache.ui.clockSecondsEnabled === true);
                return true;
            }
            return false;
        },
        'clock_seconds_enabled': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setClockPreferences(state.cache.ui.headerClockEnabled !== false, value);
                return true;
            }
            return false;
        },
        'reduce_motions': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setReduceMotions(value);
                return true;
            }
            return false;
        },
        'sound_effects': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setSoundEffects(value);
                return true;
            }
            return false;
        },
        'live_status_overlay_enabled': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setLiveStatusOverlayEnabled(value);
                return true;
            }
            return false;
        },
        'modal_states': (value: JsonValue | null | undefined): boolean => {
            const modalStates = normalizeModalStatesRecord(value);
            if (modalStates !== null) {
                state.cache.ui.modalStates = modalStates;
                terminateHandledPromise(core.queuePersist('ui'));
                return true;
            }
            return false;
        },
        'wallpaper_overlay': (value: JsonValue | null | undefined): boolean => {
            if (isNumber(value) && Number.isFinite(value)) {
                delegates.setWallpaperOverlay(value);
                return true;
            }
            return false;
        },
        'solid_background': (value: JsonValue | null | undefined): boolean => {
            if (value === null || value === undefined || isString(value)) {
                delegates.setSolidBackground(value === undefined ? null : value);
                return true;
            }
            return false;
        },
        'default_wallpaper': (value: JsonValue | null | undefined): boolean => {
            if (value === null || value === undefined || isDefaultWallpaperId(value)) {
                delegates.setDefaultWallpaper(value ?? null);
                return true;
            }
            return false;
        },
        'glass_enabled': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setGlassEnabled(value);
                return true;
            }
            return false;
        },
        'transparency_enabled': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setTransparencyEnabled(value);
                return true;
            }
            return false;
        },
        'hidden_sidebar_pages': (value: JsonValue | null | undefined): boolean => {
            if (isArray(value)) {
                delegates.setHiddenSidebarPages(normalizeStringArray(value, 200));
                return true;
            }
            return false;
        },
        'show_main_status_indicator': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setShowMainStatusIndicator(value);
                return true;
            }
            return false;
        },
        'main_state_preference_version': (value: JsonValue | null | undefined): boolean => {
            if (isNumber(value) && Number.isFinite(value)) {
                state.cache.ui.mainStatePreferenceVersion = value;
                terminateHandledPromise(core.queuePersist('ui'));
                return true;
            }
            return false;
        },
        'hidden_dashboard_elements': (value: JsonValue | null | undefined): boolean => {
            if (isArray(value)) {
                delegates.setHiddenDashboardElements(normalizeStringArray(value, 200));
                return true;
            }
            return false;
        },
        'dashboard_locked': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setDashboardLocked(value);
                return true;
            }
            return false;
        },
        'dashboard_image_card': (value: JsonValue | null | undefined): boolean => {
            if (value === null || value === undefined || isString(value)) {
                delegates.setDashboardImageCard(value === undefined ? null : value);
                return true;
            }
            return false;
        },
        'dashboard_image_card_fit': (value: JsonValue | null | undefined): boolean => {
            if (isString(value) && isImageFitType(value)) {
                delegates.setDashboardImageCardFit(value);
                return true;
            }
            return false;
        },
        'dashboard_memo': (value: JsonValue | null | undefined): boolean => {
            if (value === null || value === undefined || isString(value)) {
                delegates.setDashboardMemo(value === undefined ? null : value);
                return true;
            }
            return false;
        },
        'default_page': (value: JsonValue | null | undefined): boolean => {
            if (value === null || value === undefined || isString(value)) {
                delegates.setDefaultPage(value === undefined ? null : value);
                return true;
            }
            return false;
        },
        'chart_color_mode': (value: JsonValue | null | undefined): boolean => {
            if (isString(value) && isChartColorModeType(value)) {
                delegates.setChartColorMode(value);
                return true;
            }
            return false;
        },
        'chart_static_color': (value: JsonValue | null | undefined): boolean => {
            if (isString(value) && value.trim()) {
                delegates.setChartStaticColor(value);
                return true;
            }
            return false;
        },
        'header_auto_hide': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setHeaderAutoHide(value);
                return true;
            }
            return false;
        },
        'show_scroll_to_top_button': (value: JsonValue | null | undefined): boolean => {
            if (isBoolean(value)) {
                delegates.setShowScrollToTopButton(value);
                return true;
            }
            return false;
        },
        'page_animation': (value: JsonValue | null | undefined): boolean => {
            if (isString(value)) {
                delegates.setPageAnimation(value);
                return true;
            }
            return false;
        },
        'modal_animation': (value: JsonValue | null | undefined): boolean => {
            if (isString(value)) {
                delegates.setModalAnimation(value);
                return true;
            }
            return false;
        },
        'notification_animation': (value: JsonValue | null | undefined): boolean => {
            if (isString(value)) {
                delegates.setNotificationAnimation(value);
                return true;
            }
            return false;
        },
        'animation_speed': (value: JsonValue | null | undefined): boolean => {
            if (isString(value)) {
                delegates.setAnimationSpeed(value);
                return true;
            }
            return false;
        },
        'last_virtual_model_strategy': (value: JsonValue | null | undefined): boolean => {
            if (value === 'load_balancing' || value === 'failover') {
                state.cache.ui.lastVirtualModelStrategy = value;
                terminateHandledPromise(core.queuePersist('ui'));
                return true;
            }
            return false;
        }
    };
};

export { createPreferenceHandlers };
