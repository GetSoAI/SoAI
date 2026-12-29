/* SoAI - Preloader messages available before the language catalog loads [frontend/assets/ts/app/critical/preloaderMessages.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/i18n.ts';
import type { BootMessageCatalog } from '@core/languageservice/bootMessageCatalog.ts';
import { interpolateTranslation } from '@core/languageservice/interpolation.ts';
import type { LanguageRuntime } from '@core/languageservice/runtime.ts';

interface PreloaderMessages extends Pick<LanguageRuntime, 't'> {
    readonly language: string;
    readonly direction: 'ltr' | 'rtl';
}

const resolvePreloaderMessages = (catalog: BootMessageCatalog, requestedLanguage: string | null): PreloaderMessages => {
    const locale = catalog.locales.find((entry) => entry.code === requestedLanguage) ?? catalog.locales.find((entry) => entry.code === catalog.defaultLanguage);
    if (!locale) throw new Error('Preloader default locale is unavailable');
    return {
        language: locale.code,
        direction: locale.direction,
        t: (key, parameters = {}): string => {
            const template = locale.messages[key];
            if (template === undefined) throw new Error(`Preloader translation is unavailable: ${key}`);
            return interpolateTranslation(template, parameters, locale.direction);
        }
    };
};

const shuffled = (captions: readonly string[]): string[] =>
    captions
        .map((caption) => ({ caption, order: Math.random() }))
        .sort((left, right) => left.order - right.order)
        .map(({ caption }) => caption);

const createFinishingCaptionCycle = (messages: PreloaderMessages): (() => string) => {
    const captions = [...new Set([i18n.t('app.preloader.steps.finishing.almostReady', undefined, messages), i18n.t('app.preloader.steps.finishing.justAMoment', undefined, messages), i18n.t('app.preloader.steps.finishing.gettingReady', undefined, messages), i18n.t('app.preloader.steps.finishing.preparingWorkspace', undefined, messages), i18n.t('app.preloader.steps.finishing.finishingTouches', undefined, messages)])];
    let pending: string[] = [];
    let previous: string | null = null;
    return (): string => {
        if (pending.length === 0) {
            pending = shuffled(captions);
            if (pending[0] === previous) pending.push(...pending.splice(0, 1));
        }
        const caption = pending.shift();
        if (caption === undefined) throw new Error('Preloader finishing captions are unavailable');
        previous = caption;
        return caption;
    };
};

const applyPreloaderLanguage = (preloader: HTMLElement, messages: PreloaderMessages): void => {
    for (const element of Array.from(preloader.getElementsByClassName('page-preloader-status'))) {
        element.setAttribute('lang', messages.language);
    }
    for (const element of Array.from(preloader.getElementsByClassName('page-preloader-lockup'))) {
        element.setAttribute('aria-label', i18n.t('app.preloader.logoAlt', undefined, messages));
    }
};

export { applyPreloaderLanguage, createFinishingCaptionCycle, resolvePreloaderMessages };
export type { PreloaderMessages };
