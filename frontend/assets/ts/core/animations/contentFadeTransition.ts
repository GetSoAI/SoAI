/* SoAI - Sequenced content fade transitions [frontend/assets/ts/core/animations/contentFadeTransition.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { waitForElementAnimations } from '@core/pageTransitions.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { awaitPresentationFrame } from '@core/runtime/animationFrames.ts';

const CONTENT_FADE_TRANSITION_DURATION_MS = 240;
const contentTransitionSequences = new WeakMap<HTMLElement, number>();

interface ContentFadeTransitionOptions {
    elements: readonly HTMLElement[];
    render: () => void;
    subtree?: boolean;
    holdEmptyFrame?: boolean;
    motion?: {
        exitDurationMs: number;
        enterDurationMs: number;
        enterEasing: string;
        delayMs: number;
        translateFrom: string;
    };
}

const nextContentTransitionSequence = (elements: readonly HTMLElement[]): number => {
    const sequence = elements.reduce((highest, element) => Math.max(highest, contentTransitionSequences.get(element) ?? 0), 0) + 1;
    elements.forEach((element) => {
        contentTransitionSequences.set(element, sequence);
    });
    return sequence;
};

const cancelContentAnimations = (elements: readonly HTMLElement[], options: { preserveOpacity?: boolean; subtree?: boolean } = {}): void => {
    elements.forEach((element) => {
        if (options.preserveOpacity === true) {
            element.style.opacity = getComputedStyle(element).opacity;
        }
        element.getAnimations?.({ subtree: options.subtree ?? true }).forEach((animation) => animation.cancel());
    });
};

const isContentTransitionCurrent = (elements: readonly HTMLElement[], sequence: number): boolean => {
    return elements.every((element) => element.isConnected && contentTransitionSequences.get(element) === sequence);
};

const cancelAnimationGroup = (animations: readonly Animation[]): void => {
    animations.forEach((animation) => animation.cancel());
};

const clearContentOpacity = (elements: readonly HTMLElement[]): void => {
    elements.forEach((element) => {
        element.style.opacity = '';
    });
};

const waitForContentAnimations = async (elements: readonly HTMLElement[], animations: readonly Animation[]): Promise<void> => {
    const element = elements[0];
    if (!element) throw new Error('Content fade requires an animation owner');
    try {
        await waitForElementAnimations(element, { ensureStarted: false, animations });
    } catch (error) {
        if (!isAbortError(error)) errorHandler.warn('ContentFadeTransition', 'Content animation did not complete', ensureError(error));
    }
};

const finishContentFadeIn = (elements: readonly HTMLElement[], sequence: number): void => {
    if (!isContentTransitionCurrent(elements, sequence)) {
        return;
    }
    clearContentOpacity(elements);
};

const createContentFadeInAnimations = ({ elements, motion }: ContentFadeTransitionOptions): Animation[] => {
    return elements
        .filter((element) => !element.hidden)
        .map((element) => {
            const previousOpacity = element.style.opacity;
            element.style.opacity = '';
            const opacity = getComputedStyle(element).opacity;
            element.style.opacity = previousOpacity;
            const from = motion ? { opacity: 0, translate: motion.translateFrom } : { opacity: 0 };
            return element.animate([from, { opacity }], {
                duration: motion?.enterDurationMs ?? scaleAnimationDurationMs(CONTENT_FADE_TRANSITION_DURATION_MS, element),
                delay: motion?.delayMs ?? 0,
                easing: motion?.enterEasing ?? 'ease',
                fill: 'both'
            });
        });
};

const finishContentFadeOut = async (options: ContentFadeTransitionOptions, sequence: number): Promise<void> => {
    if (!isContentTransitionCurrent(options.elements, sequence)) {
        return;
    }
    options.elements.forEach((element) => {
        element.style.opacity = '0';
    });
    options.render();
    if (!isContentTransitionCurrent(options.elements, sequence)) return;
    for (const element of options.elements) {
        for (const animation of element.getAnimations({ subtree: options.subtree ?? true })) {
            if (animation instanceof CSSTransition) animation.finish();
        }
    }
    if (options.holdEmptyFrame && (await awaitPresentationFrame(null, 'Content fade frame superseded.')) === 'frame') {
        await awaitPresentationFrame(null, 'Content fade frame superseded.');
    }
    if (!isContentTransitionCurrent(options.elements, sequence)) return;
    if (options.elements.some((element) => element.ownerDocument.visibilityState === 'hidden')) {
        clearContentOpacity(options.elements);
        return;
    }
    const fadeInAnimations = createContentFadeInAnimations(options);
    terminateHandledPromise(
        waitForContentAnimations(options.elements, fadeInAnimations).then(() => {
            finishContentFadeIn(options.elements, sequence);
            cancelAnimationGroup(fadeInAnimations);
        })
    );
};

const createContentFadeOutAnimations = (elements: readonly HTMLElement[], motion: ContentFadeTransitionOptions['motion']): Animation[] => {
    return elements.flatMap((element) => {
        const startOpacity = element.style.opacity || getComputedStyle(element).opacity;
        element.style.opacity = '0';
        if (element.hidden) return [];
        return [
            element.animate([{ opacity: startOpacity }, { opacity: 0 }], {
                duration: motion?.exitDurationMs ?? scaleAnimationDurationMs(CONTENT_FADE_TRANSITION_DURATION_MS, element),
                easing: 'ease',
                fill: 'backwards'
            })
        ];
    });
};

const renderContentImmediately = (options: ContentFadeTransitionOptions): void => {
    nextContentTransitionSequence(options.elements);
    cancelContentAnimations(options.elements, { subtree: options.subtree ?? true });
    clearContentOpacity(options.elements);
    options.render();
};

const transitionContentElements = (options: ContentFadeTransitionOptions): void => {
    const elements = options.elements.filter((element) => element.isConnected);
    const sequence = nextContentTransitionSequence(elements);
    const subtree = options.subtree ?? true;
    const durationMs = options.motion?.exitDurationMs ?? CONTENT_FADE_TRANSITION_DURATION_MS;
    cancelContentAnimations(elements, { preserveOpacity: true, subtree });
    if (!elements.length || elements.every((element) => scaleAnimationDurationMs(durationMs, element) === 0) || !elements.some((element) => element.hasChildNodes()) || elements.some((element) => element.ownerDocument.visibilityState === 'hidden' || typeof element.animate !== 'function' || typeof element.getAnimations !== 'function')) {
        options.render();
        clearContentOpacity(elements);
        return;
    }
    const fadeOutAnimations = createContentFadeOutAnimations(elements, options.motion);
    terminateHandledPromise(
        waitForContentAnimations(elements, fadeOutAnimations).then(() => {
            cancelAnimationGroup(fadeOutAnimations);
            return finishContentFadeOut({ ...options, elements }, sequence);
        })
    );
};

export { renderContentImmediately, transitionContentElements };
