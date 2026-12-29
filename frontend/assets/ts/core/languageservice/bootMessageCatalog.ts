/* SoAI - Startup translation contracts available before catalog requests [frontend/assets/ts/core/languageservice/bootMessageCatalog.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { TranslationKey } from '@core/i18n/index.ts';

const BOOT_MESSAGE_KEYS = ['app.errors.initFailed', 'app.errors.unknown', 'app.errors.reference', 'app.errors.stages.entrypoint', 'app.errors.stages.criticalServices', 'app.errors.stages.authentication', 'app.errors.stages.session', 'app.errors.stages.routeRendering', 'app.errors.stages.background', 'app.errors.editionIntegrity.title', 'app.errors.editionIntegrity.message', 'app.errors.discoveryHelp.heading', 'app.errors.discoveryHelp.items.backendRunning', 'app.errors.discoveryHelp.items.discoveryReachable', 'app.errors.discoveryHelp.items.noFirewall', 'app.errors.discoveryHelp.defaultPorts', 'common.actions.reloadPage', 'detached.errors.initFailed', 'app.detachedWindow.errors.noPageSpecified', 'app.detachedWindow.errors.initializationFailed'] satisfies readonly TranslationKey[];

const PRELOADER_FINISHING_MESSAGE_KEYS = ['app.preloader.steps.finishing.almostReady', 'app.preloader.steps.finishing.justAMoment', 'app.preloader.steps.finishing.gettingReady', 'app.preloader.steps.finishing.preparingWorkspace', 'app.preloader.steps.finishing.finishingTouches'] satisfies readonly TranslationKey[];

const PRELOADER_MESSAGE_KEYS = ['app.preloader.logoAlt', 'app.preloader.steps.connecting', 'app.preloader.steps.loadingInterface', ...PRELOADER_FINISHING_MESSAGE_KEYS] satisfies readonly TranslationKey[];

const LAUNCHER_SPLASH_MESSAGE_KEYS = ['app.preloader.logoAlt', 'app.preloader.steps.preparing', 'app.preloader.steps.starting', 'app.preloader.steps.opening', 'app.preloader.steps.reconnecting', 'app.preloader.steps.waitingForStop', 'app.preloader.steps.finishingUpdate', 'app.preloader.steps.installingUpdate', 'app.preloader.steps.openingUpdate', 'app.preloader.notices.reopen', 'app.preloader.notices.duration', 'app.preloader.failures.startup', 'app.preloader.failures.reopen', 'app.preloader.failures.updateTimeout', 'app.preloader.failures.restartAfterUpdate', 'app.preloader.failures.startFromShortcut', 'app.preloader.failures.detailsLocation', 'app.preloader.failures.webViewStopped', ...PRELOADER_FINISHING_MESSAGE_KEYS] satisfies readonly TranslationKey[];
type LauncherSplashMessageKey = (typeof LAUNCHER_SPLASH_MESSAGE_KEYS)[number];
interface BootMessageLocale {
    code: string;
    direction: 'ltr' | 'rtl';
    messages: Record<string, string>;
}
interface BootMessageCatalog {
    defaultLanguage: string;
    locales: BootMessageLocale[];
}

export { BOOT_MESSAGE_KEYS, LAUNCHER_SPLASH_MESSAGE_KEYS, PRELOADER_MESSAGE_KEYS };
export type { BootMessageCatalog, LauncherSplashMessageKey };
