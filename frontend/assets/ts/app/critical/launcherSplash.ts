/* SoAI - Desktop launcher splash page runtime [frontend/assets/ts/app/critical/launcherSplash.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { applyPreloaderLanguage, resolvePreloaderMessages, type PreloaderMessages } from '@app/critical/preloaderMessages.ts';
import { createPreloaderSequence, type PreloaderTheme } from '@app/critical/preloaderSequence.ts';
import { i18n } from '@core/i18n/i18n.ts';
import type { BootMessageCatalog, LauncherSplashMessageKey } from '@core/languageservice/bootMessageCatalog.ts';
import { isJsonArray, isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';

type LauncherSplashExitState = 'idle' | 'pending' | 'completed' | 'failed';

interface LauncherSplash {
    readonly render: (state: JsonValue) => void;
    readonly beginExit: () => boolean;
    readonly exitState: () => LauncherSplashExitState;
    readonly isStyled: () => boolean;
}

interface LauncherSplashState {
    readonly theme: PreloaderTheme;
    readonly interfaceScale: number;
    readonly language: string;
    readonly startedAt: number;
    readonly failed: boolean;
    readonly status: JsonObject;
    readonly detail: JsonObject[];
}

declare global {
    var soaiLauncherSplash: LauncherSplash | undefined;
}

declare const __SOAI_LAUNCHER_SPLASH_MESSAGES__: BootMessageCatalog;

const INTERFACE_SCALES: ReadonlySet<number> = new Set([50, 75, 100, 125, 150]);
const EXITING_CLASS = 'page-preloader--exiting';

type LauncherCaptionKey = Exclude<LauncherSplashMessageKey, 'app.preloader.logoAlt'>;
type LauncherCaption = (messages: PreloaderMessages, parameters: Record<string, string>) => string;

const LAUNCHER_CAPTIONS: Readonly<Record<LauncherCaptionKey, LauncherCaption>> = {
    'app.preloader.steps.preparing': (messages) => i18n.t('app.preloader.steps.preparing', undefined, messages),
    'app.preloader.steps.starting': (messages) => i18n.t('app.preloader.steps.starting', undefined, messages),
    'app.preloader.steps.opening': (messages) => i18n.t('app.preloader.steps.opening', undefined, messages),
    'app.preloader.steps.reconnecting': (messages) => i18n.t('app.preloader.steps.reconnecting', undefined, messages),
    'app.preloader.steps.waitingForStop': (messages) => i18n.t('app.preloader.steps.waitingForStop', undefined, messages),
    'app.preloader.steps.finishingUpdate': (messages) => i18n.t('app.preloader.steps.finishingUpdate', undefined, messages),
    'app.preloader.steps.installingUpdate': (messages, parameters) => i18n.t('app.preloader.steps.installingUpdate', parameters, messages),
    'app.preloader.steps.openingUpdate': (messages, parameters) => i18n.t('app.preloader.steps.openingUpdate', parameters, messages),
    'app.preloader.steps.finishing.almostReady': (messages) => i18n.t('app.preloader.steps.finishing.almostReady', undefined, messages),
    'app.preloader.steps.finishing.justAMoment': (messages) => i18n.t('app.preloader.steps.finishing.justAMoment', undefined, messages),
    'app.preloader.steps.finishing.gettingReady': (messages) => i18n.t('app.preloader.steps.finishing.gettingReady', undefined, messages),
    'app.preloader.steps.finishing.preparingWorkspace': (messages) => i18n.t('app.preloader.steps.finishing.preparingWorkspace', undefined, messages),
    'app.preloader.steps.finishing.finishingTouches': (messages) => i18n.t('app.preloader.steps.finishing.finishingTouches', undefined, messages),
    'app.preloader.notices.reopen': (messages) => i18n.t('app.preloader.notices.reopen', undefined, messages),
    'app.preloader.notices.duration': (messages) => i18n.t('app.preloader.notices.duration', undefined, messages),
    'app.preloader.failures.startup': (messages) => i18n.t('app.preloader.failures.startup', undefined, messages),
    'app.preloader.failures.reopen': (messages) => i18n.t('app.preloader.failures.reopen', undefined, messages),
    'app.preloader.failures.updateTimeout': (messages) => i18n.t('app.preloader.failures.updateTimeout', undefined, messages),
    'app.preloader.failures.restartAfterUpdate': (messages) => i18n.t('app.preloader.failures.restartAfterUpdate', undefined, messages),
    'app.preloader.failures.startFromShortcut': (messages) => i18n.t('app.preloader.failures.startFromShortcut', undefined, messages),
    'app.preloader.failures.detailsLocation': (messages, parameters) => i18n.t('app.preloader.failures.detailsLocation', parameters, messages),
    'app.preloader.failures.webViewStopped': (messages) => i18n.t('app.preloader.failures.webViewStopped', undefined, messages)
};

const isLauncherCaptionKey = (value: string): value is LauncherCaptionKey => Object.hasOwn(LAUNCHER_CAPTIONS, value);

const readState = (input: JsonValue): LauncherSplashState => {
    if (!isJsonObject(input)) throw new TypeError('Launcher splash state must be an object');
    const { theme, interfaceScale, language, startedAt, failed, status, detail } = input;
    if ((theme !== 'light' && theme !== 'dark') || typeof interfaceScale !== 'number' || !INTERFACE_SCALES.has(interfaceScale) || typeof language !== 'string' || typeof startedAt !== 'number' || typeof failed !== 'boolean' || !isJsonObject(status) || !isJsonArray(detail) || !detail.every(isJsonObject)) {
        throw new TypeError('Launcher splash state is malformed');
    }
    return { theme, interfaceScale, language, startedAt, failed, status, detail: detail.filter(isJsonObject) };
};

const resolveMessage = (message: JsonObject, messages: PreloaderMessages): string => {
    const { key, parameters, text } = message;
    if (typeof text === 'string') return text;
    if (typeof key !== 'string' || !isLauncherCaptionKey(key)) throw new TypeError('Launcher splash message key is unknown');
    const values: Record<string, string> = {};
    if (isJsonObject(parameters)) {
        for (const [name, value] of Object.entries(parameters)) {
            if (typeof value === 'string') values[name] = value;
        }
    }
    return LAUNCHER_CAPTIONS[key](messages, values);
};

const installLauncherSplash = (): void => {
    const root = document.documentElement;
    const preloader = document.getElementsByClassName('page-preloader')[0];
    if (!(preloader instanceof HTMLElement)) throw new Error('Launcher splash markup is missing');
    const sequence = createPreloaderSequence(root, preloader);
    let startedAt = 0;
    let language: string | null = null;
    let failure: string | null = null;
    let exitState: LauncherSplashExitState = 'idle';
    sequence.hold();

    const render = (input: JsonValue): void => {
        const state = readState(input);
        const messages = resolvePreloaderMessages(__SOAI_LAUNCHER_SPLASH_MESSAGES__, state.language);
        if (!root.classList.contains(`theme-${state.theme}`)) sequence.setTheme(state.theme);
        root.setAttribute('data-interface-scale', String(state.interfaceScale));
        if (messages.language !== language) {
            language = messages.language;
            applyPreloaderLanguage(preloader, messages);
        }
        const status = resolveMessage(state.status, messages);
        const detail = state.detail.map((message) => resolveMessage(message, messages)).join('\n\n') || null;
        if (state.failed) {
            const next = `${status}\n${detail ?? ''}`;
            if (failure !== next) {
                failure = next;
                sequence.fail(status, detail);
            }
            return;
        }
        if (state.startedAt > 0 && state.startedAt !== startedAt) {
            startedAt = state.startedAt;
            failure = null;
            exitState = 'idle';
            preloader.classList.remove(EXITING_CLASS);
            preloader.setAttribute('aria-hidden', 'false');
            sequence.start(startedAt);
        }
        sequence.setStep(status, startedAt);
        sequence.setDetail(detail);
    };

    const beginExit = (): boolean => {
        if (exitState === 'pending' || exitState === 'completed') return true;
        exitState = 'pending';
        sequence.stop();
        preloader.classList.add(EXITING_CLASS);
        preloader.setAttribute('aria-hidden', 'true');
        requestAnimationFrame(() => {
            const exits = preloader.getAnimations().filter((animation) => animation instanceof CSSAnimation && animation.animationName === 'preloader-exit');
            const exit = exits[0];
            if (exits.length !== 1 || !exit) {
                exitState = 'failed';
                return;
            }
            exit.finished.then(
                () => {
                    exitState = 'completed';
                },
                () => {
                    exitState = 'failed';
                }
            );
        });
        return true;
    };

    globalThis.soaiLauncherSplash = Object.freeze({
        render,
        beginExit,
        exitState: (): LauncherSplashExitState => exitState,
        isStyled: (): boolean => getComputedStyle(root).getPropertyValue('--boot-spinner-size').trim() !== ''
    });
};

export { installLauncherSplash };
