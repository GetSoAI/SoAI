/* SoAI - WebUI boot preloader [frontend/assets/ts/app/critical/preloader.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { applyPreloaderLanguage, createFinishingCaptionCycle, resolvePreloaderMessages, type PreloaderMessages } from '@app/critical/preloaderMessages.ts';
import { createPreloaderSequence, type PreloaderSequence } from '@app/critical/preloaderSequence.ts';
import { resolveDesktopLauncherBootHandoff } from '@core/desktophost/desktopLauncher.ts';
import { dom } from '@core/dom/dom.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/i18n.ts';
import type { BootMessageCatalog } from '@core/languageservice/bootMessageCatalog.ts';
import { parseRequiredJsonText } from '@core/serialization/json.ts';
import { STORAGE_LOCAL_KEYS } from '@core/storage/keys.ts';
import { readStorageText } from '@core/storage/ttlStorageCache.ts';
import { isString } from '@core/typeGuards.ts';

declare const __SOAI_PRELOADER_MESSAGES__: BootMessageCatalog;

const MODULE_ID = 'critical.preloader';

type PreloaderStep = 'loadingInterface' | 'restoringSession';

let activePreloader: { readonly sequence: PreloaderSequence; readonly messages: PreloaderMessages; readonly nextFinishingCaption: () => string } | null = null;

const readStoredLanguage = (): string | null => {
    try {
        const stored = readStorageText('localStorage', STORAGE_LOCAL_KEYS.language);
        const language = stored === null ? null : parseRequiredJsonText(stored);
        return isString(language) ? language.trim() : null;
    } catch (error) {
        errorHandler.debug(MODULE_ID, 'Stored language preference is unavailable to the preloader', ensureError(error));
        return null;
    }
};

const resolveTimelineOrigin = (preloader: HTMLElement): number => {
    const spinner = preloader.getElementsByClassName('page-preloader-spinner')[0];
    const startTime = spinner && typeof spinner.getAnimations === 'function' ? spinner.getAnimations()[0]?.startTime : null;
    return typeof startTime === 'number' ? Date.now() - (performance.now() - startTime) : Date.now();
};

const startPreloader = (): void => {
    const preloader = dom.resolve('#page-preloader');
    if (!(preloader instanceof HTMLElement) || preloader.getElementsByClassName('page-preloader-lockup').length === 0 || resolveDesktopLauncherBootHandoff()) {
        return;
    }
    const messages = resolvePreloaderMessages(__SOAI_PRELOADER_MESSAGES__, readStoredLanguage());
    const sequence = createPreloaderSequence(document.documentElement, preloader);
    const startedAt = resolveTimelineOrigin(preloader);
    activePreloader = { sequence, messages, nextFinishingCaption: createFinishingCaptionCycle(messages) };
    applyPreloaderLanguage(preloader, messages);
    sequence.start(startedAt);
    sequence.setStep(i18n.t('app.preloader.steps.connecting', undefined, messages), startedAt);
};

const showPreloaderStep = (step: PreloaderStep): void => {
    if (!activePreloader) return;
    const { sequence, messages, nextFinishingCaption } = activePreloader;
    if (step === 'loadingInterface') sequence.setStep(i18n.t('app.preloader.steps.loadingInterface', undefined, messages));
    else sequence.setRotatingStep(nextFinishingCaption(), nextFinishingCaption);
};

const stopPreloader = (): void => {
    activePreloader?.sequence.stop();
    activePreloader = null;
};

export { showPreloaderStep, startPreloader, stopPreloader };
