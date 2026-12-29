/* SoAI - Preloader wordmark sequence shared by the WebUI and the desktop launcher splash [frontend/assets/ts/app/critical/preloaderSequence.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { sleepMs } from '@core/primitives/sleepMs.ts';
import { sleepMsAbortable } from '@core/primitives/sleepMsAbortable.ts';
import { createDeferred } from '@core/runtime/deferred.ts';

type PreloaderTheme = 'light' | 'dark';

interface PreloaderSequence {
    readonly hold: () => void;
    readonly stop: () => void;
    readonly start: (startedAt: number) => void;
    readonly setStep: (text: string, since?: number) => void;
    readonly setRotatingStep: (text: string, nextText: () => string) => void;
    readonly setDetail: (text: string | null) => void;
    readonly fail: (heading: string, detail: string | null) => void;
    readonly setTheme: (theme: PreloaderTheme) => void;
}

interface PreloaderNodes {
    readonly logos: HTMLImageElement[];
    readonly spinners: HTMLElement[];
    readonly placement: HTMLElement[];
    readonly status: HTMLElement | null;
}

const MODULE_ID = 'critical.preloaderSequence';
const LOGO_READY_CLASS = 'preloader-logo-ready';
const STATUS_READY_CLASS = 'preloader-status-ready';
const FAILED_CLASS = 'preloader-failed';
const REVEAL_ANIMATION_PREFIX = 'preloader-reveal-';
const STEP_CLASS = 'page-preloader-step';
const DETAIL_CLASS = 'page-preloader-status-detail';
const REVEAL_DELAY_MS = 3000;
const STATUS_AFTER_LOGO_MS = 3000;
const FONT_WAIT_LIMIT_MS = 1500;
const STEP_MIN_DWELL_MS = 1400;
const STEP_ROTATION_MS = 5000;
const decodedLogos = new Map<string, Promise<HTMLImageElement>>();

const logoSource = (theme: PreloaderTheme): string => `./assets/img/soai/soai-logo-${theme}.png`;

const preloadLogo = (source: string, priority: 'auto' | 'low' = 'auto'): Promise<HTMLImageElement> => {
    const cached = decodedLogos.get(source);
    if (cached) return cached;
    const loaded = createDeferred<HTMLImageElement>();
    const image = new Image();
    image.decoding = 'async';
    image.fetchPriority = priority;
    image.onload = (): void => {
        if (typeof image.decode !== 'function') {
            loaded.resolve(image);
            return;
        }
        image.decode().then(
            () => loaded.resolve(image),
            () => loaded.reject(new Error(`Preloader logo could not be decoded: ${source}`))
        );
    };
    image.onerror = (): void => loaded.reject(new Error(`Preloader logo could not be loaded: ${source}`));
    image.src = source;
    decodedLogos.set(source, loaded.promise);
    loaded.promise.catch(() => decodedLogos.delete(source));
    return loaded.promise;
};

const waitUntil = (moment: number): Promise<void> => sleepMs(moment - Date.now());

const reportFailure = <T>(error: T): void => {
    errorHandler.error(MODULE_ID, 'Preloader sequence failed', ensureError(error));
};

const isCssAnimation = (animation: Animation): animation is CSSAnimation => typeof CSSAnimation !== 'undefined' && animation instanceof CSSAnimation;

const isRevealAnimation = (animation: Animation): boolean => isCssAnimation(animation) && animation.animationName.startsWith(REVEAL_ANIMATION_PREFIX);

const animationsOf = (elements: readonly Element[], accept: (animation: Animation) => boolean, subtree = false): Animation[] => elements.flatMap((element) => (typeof element.getAnimations === 'function' ? element.getAnimations({ subtree }).filter(accept) : []));

const pinAnimations = (animations: readonly Animation[], origin: number): void => {
    const elapsed = Math.max(0, Date.now() - origin);
    const timelineNow = performance.now();
    for (const animation of animations) {
        animation.startTime = timelineNow - elapsed;
    }
};

const elementsByClass = <T extends Element>(root: Element, className: string, accept: (element: Element) => element is T): T[] => Array.from(root.getElementsByClassName(className)).filter(accept);

const isImage = (element: Element): element is HTMLImageElement => element instanceof HTMLImageElement;

const isHtmlElement = (element: Element): element is HTMLElement => element instanceof HTMLElement;

const resolveNodes = (preloader: HTMLElement): PreloaderNodes => ({
    logos: elementsByClass(preloader, 'page-preloader-logo', isImage),
    spinners: elementsByClass(preloader, 'page-preloader-spinner', isHtmlElement),
    placement: [...elementsByClass(preloader, 'page-preloader-stage', isHtmlElement), ...elementsByClass(preloader, 'page-preloader-lockup', isHtmlElement)],
    status: elementsByClass(preloader, 'page-preloader-status', isHtmlElement)[0] ?? null
});

const createStepLine = (text: string, ...states: string[]): HTMLSpanElement => {
    const line = document.createElement('span');
    line.className = [STEP_CLASS, ...states.map((state) => `${STEP_CLASS}--${state}`)].join(' ');
    line.textContent = text;
    return line;
};

const retireStepLine = (line: HTMLElement): void => {
    const { opacity, transform } = getComputedStyle(line);
    line.style.setProperty('opacity', opacity);
    line.style.setProperty('transform', transform);
    line.classList.remove(`${STEP_CLASS}--entering`);
    line.classList.add(`${STEP_CLASS}--leaving`);
    line.setAttribute('aria-hidden', 'true');
    const remove = (): void => line.remove();
    Promise.all(animationsOf([line], () => true).map((animation) => animation.finished)).then(remove, remove);
};

const createPathSegment = (segment: string): HTMLSpanElement => {
    const span = document.createElement('span');
    span.className = `${DETAIL_CLASS}-segment`;
    span.textContent = segment;
    return span;
};

const createDetailParagraph = (text: string): HTMLParagraphElement => {
    const paragraph = document.createElement('p');
    paragraph.className = DETAIL_CLASS;
    paragraph.replaceChildren(...text.split(/(\s+)/u).flatMap((token): Array<string | Node> => (/[\\/]/u.test(token) ? token.split(/(?<=[\\/])/u).map(createPathSegment) : [token])));
    return paragraph;
};

const createPreloaderSequence = (root: HTMLElement, preloader: HTMLElement): PreloaderSequence => {
    const nodes = resolveNodes(preloader);
    let sequence = 0;
    let latestStep: string | null = null;
    let shownStep: string | null = null;
    let shownAt = 0;
    let stepAvailableSince: number | null = null;
    let statusRevealed = false;
    let rotation: (() => string) | null = null;
    let pendingAdvance: AbortController | null = null;
    let stopped = false;
    let announceStep: () => void = () => undefined;
    let stepReady: Promise<void> = Promise.resolve();

    const theme = (): PreloaderTheme => (root.classList.contains('theme-light') ? 'light' : 'dark');

    const showLogo = async (): Promise<void> => {
        const source = logoSource(theme());
        await preloadLogo(source);
        if (source !== logoSource(theme())) return showLogo();
        for (const logo of nodes.logos) {
            if (logo.getAttribute('src') !== source) logo.src = source;
        }
    };

    const syncThemeLogo = (): void => {
        if (nodes.logos.some((logo) => logo.getAttribute('src'))) showLogo().catch(reportFailure);
    };

    const themeObserver = new MutationObserver(syncThemeLogo);
    themeObserver.observe(root, { attributes: true, attributeFilter: ['class'] });

    const showLogoAndPrepareAlternate = async (): Promise<boolean> => {
        const logoShown = await tryShowLogo();
        if (logoShown) preloadLogo(logoSource(theme() === 'light' ? 'dark' : 'light'), 'low').catch(reportFailure);
        return logoShown;
    };

    const tryShowLogo = (): Promise<boolean> =>
        showLogo().then(
            () => true,
            (error) => {
                reportFailure(error);
                return false;
            }
        );

    const reveal = (className: string, origin: number, elements: readonly Element[]): void => {
        root.classList.add(className);
        pinAnimations(animationsOf(elements, isRevealAnimation), origin);
    };

    const swapStep = (status: HTMLElement, incoming: HTMLElement): void => {
        for (const line of elementsByClass(status, STEP_CLASS, isHtmlElement)) {
            if (!line.classList.contains(`${STEP_CLASS}--leaving`)) retireStepLine(line);
        }
        status.insertBefore(incoming, elementsByClass(status, DETAIL_CLASS, isHtmlElement)[0] ?? null);
    };

    const clearAdvance = (): void => pendingAdvance?.abort();

    const advanceStep = (): void => {
        if (!nodes.status) return;
        if (latestStep === shownStep && rotation) latestStep = rotation();
        if (latestStep !== null && latestStep !== shownStep) {
            shownStep = latestStep;
            swapStep(nodes.status, createStepLine(shownStep, 'entering'));
        }
        shownAt = Date.now();
        scheduleAdvance();
    };

    const scheduleAdvance = (): void => {
        clearAdvance();
        if (stopped || !statusRevealed || !nodes.status || !preloader.isConnected) return;
        const dueAt = latestStep !== shownStep ? shownAt + STEP_MIN_DWELL_MS : rotation ? shownAt + STEP_ROTATION_MS : null;
        if (dueAt === null) return;
        const advance = new AbortController();
        pendingAdvance = advance;
        sleepMsAbortable(advance.signal, dueAt - Date.now()).then(advanceStep, (error) => {
            if (!isAbortError(error)) reportFailure(error);
        });
    };

    const showStep = (text: string, since?: number): void => {
        const trimmed = text.trim();
        if (stopped || !trimmed || !nodes.status) return;
        latestStep = trimmed;
        if (statusRevealed) {
            scheduleAdvance();
            return;
        }
        shownStep = trimmed;
        shownAt = Date.now();
        nodes.status.replaceChildren(createStepLine(trimmed), ...elementsByClass(nodes.status, DETAIL_CLASS, isHtmlElement));
        if (stepAvailableSince === null) {
            stepAvailableSince = Math.min(since ?? shownAt, shownAt);
            announceStep();
        }
    };

    const setStep = (text: string, since?: number): void => {
        if (stopped) return;
        rotation = null;
        showStep(text, since);
    };

    const setRotatingStep = (text: string, nextText: () => string): void => {
        if (stopped) return;
        rotation = nextText;
        showStep(text);
    };

    const setDetail = (text: string | null): void => {
        if (stopped || !nodes.status) return;
        const current = elementsByClass(nodes.status, DETAIL_CLASS, isHtmlElement)[0];
        const next = text?.trim() ? text.trim() : null;
        if ((current?.textContent ?? null) === next) return;
        current?.remove();
        if (next !== null) nodes.status.append(createDetailParagraph(next));
    };

    const live = (token: number): boolean => !stopped && token === sequence && preloader.isConnected;

    const run = async (startedAt: number, token: number): Promise<void> => {
        pinAnimations(
            animationsOf(nodes.spinners, (animation) => !isRevealAnimation(animation), true),
            startedAt
        );
        const logoAt = startedAt + REVEAL_DELAY_MS;
        const statusAt = logoAt + STATUS_AFTER_LOGO_MS;
        const [logoShown] = await Promise.all([showLogoAndPrepareAlternate(), waitUntil(logoAt)]);
        if (!live(token)) return;
        if (logoShown) reveal(LOGO_READY_CLASS, logoAt, [...nodes.placement, ...nodes.logos, ...nodes.spinners]);
        const fontReady = Promise.race([
            document.fonts.load('500 1em SoAIType').then(
                () => undefined,
                () => undefined
            ),
            sleepMs(FONT_WAIT_LIMIT_MS)
        ]);
        await Promise.all([waitUntil(statusAt), fontReady, stepReady]);
        if (!live(token) || !nodes.status) return;
        const revealAt = Math.max(statusAt, stepAvailableSince ?? statusAt);
        reveal(STATUS_READY_CLASS, revealAt, [nodes.status]);
        statusRevealed = true;
        shownAt = Math.max(shownAt, revealAt);
        scheduleAdvance();
    };

    const cancel = (): void => {
        sequence += 1;
        rotation = null;
        clearAdvance();
    };

    return {
        hold: (): void => {
            for (const animation of animationsOf(nodes.spinners, () => true, true)) {
                animation.pause();
                animation.currentTime = 0;
            }
        },
        stop: (): void => {
            stopped = true;
            themeObserver.disconnect();
            cancel();
        },
        start: (startedAt: number): void => {
            if (stopped) return;
            cancel();
            root.classList.remove(LOGO_READY_CLASS, STATUS_READY_CLASS, FAILED_CLASS);
            latestStep = shownStep = stepAvailableSince = null;
            statusRevealed = false;
            const announced = createDeferred();
            stepReady = announced.promise;
            announceStep = (): void => announced.resolve();
            run(startedAt, sequence).catch(reportFailure);
        },
        setStep,
        setRotatingStep,
        setDetail,
        fail: (heading: string, detail: string | null): void => {
            if (stopped) return;
            cancel();
            const token = sequence;
            tryShowLogo()
                .then((logoShown) => {
                    if (!live(token)) return;
                    root.classList.add(FAILED_CLASS, STATUS_READY_CLASS);
                    root.classList.toggle(LOGO_READY_CLASS, logoShown);
                    if (!nodes.status) return;
                    setDetail(null);
                    if (statusRevealed) swapStep(nodes.status, createStepLine(heading, 'entering', 'failure'));
                    else nodes.status.replaceChildren(createStepLine(heading, 'failure'));
                    setDetail(detail);
                })
                .catch(reportFailure);
        },
        setTheme: (next: PreloaderTheme): void => {
            root.classList.remove('theme-dark', 'theme-light');
            root.classList.add(`theme-${next}`);
            root.style.setProperty('color-scheme', next);
            syncThemeLogo();
        }
    };
};

export { createPreloaderSequence };
export type { PreloaderSequence, PreloaderTheme };
