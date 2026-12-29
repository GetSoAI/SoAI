/* SoAI - Settings page load data mappers [frontend/assets/ts/pages/settings/controllers/page/loadDataMappers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { SettingsUiPreferenceHost } from '@pages/settings/controllers/page/contracts.ts';

const createUiPrefsSnapshot = (page: SettingsUiPreferenceHost) => {
    const storage = page.owners.storage;
    const languageService = page.owners.languageService;
    return {
        language: languageService.getLanguage(),
        promptEnhancerModel: storage.getPromptEnhancerModel(),
        clockFormat: storage.getClockFormat(),
        regionalLocale: storage.getRegionalLocale(),
        dateFormat: storage.getDateFormat(),
        measurementUnits: storage.getMeasurementUnits(),
        ...storage.browserPreferences.read(),
        firstDayOfWeek: storage.getFirstDayOfWeek(),
        notificationVolume: storage.getNotificationVolume(),
        notificationDuration: storage.getNotificationDuration(),
        codeRecognitionEnabled: storage.getCodeRecognitionEnabled(),
        headerClockEnabled: storage.getHeaderClockEnabled(),
        clockSecondsEnabled: storage.getClockSecondsEnabled(),
        soundEffects: storage.getSoundEffects(),
        liveStatusOverlayEnabled: storage.getLiveStatusOverlayEnabled(),
        theme: storage.getTheme(),
        accentColor: storage.getAccentColor(),
        surfaceColor: storage.getSurfaceColor(),
        reduceMotions: storage.getReduceMotions(),
        glassEnabled: storage.getGlassEnabled(),
        transparencyEnabled: storage.getTransparencyEnabled(),
        pageAnimation: storage.getPageAnimation(),
        modalAnimation: storage.getModalAnimation(),
        notificationAnimation: storage.getNotificationAnimation(),
        animationSpeed: storage.getAnimationSpeed(),
        interfaceScale: storage.getInterfaceScale(),
        interfaceFont: storage.getInterfaceFont(),
        wallpaperOverlay: storage.getWallpaperOverlay(),
        headerAutoHide: storage.getHeaderAutoHide(),
        showScrollToTopButton: storage.getShowScrollToTopButton(),
        showMainStatusIndicator: storage.getShowMainStatusIndicator(),
        dashboardLocked: storage.getDashboardLocked(),
        defaultPage: storage.getDefaultPage(),
        chartColorMode: storage.getChartColorMode(),
        chartStaticColor: storage.getChartStaticColor()
    };
};

export { createUiPrefsSnapshot };
