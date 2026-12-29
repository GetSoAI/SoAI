/* SoAI - Presence enter/exit orchestration with exit holds [frontend/assets/ts/core/animations/presence/presenceTransitions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CSS_CLASSES } from '@core/cssConstants.ts';
import { animatePresenceExit, preparePresenceEnter, stopPresenceAnimation, validatePresenceOpacityOptions, type PresenceOpacityOptions } from '@core/animations/presence/presenceMotion.ts';

const PRESENCE_STATE_ATTRIBUTE = 'data-presence-state';
const PRESENCE_EXITING_STATE = 'exiting';
const PRESENCE_EXITING_SELECTOR = `[${PRESENCE_STATE_ATTRIBUTE}='${PRESENCE_EXITING_STATE}']`;
type PresenceCompletion = (element: HTMLElement) => void;

interface PresenceHold {
    heldDisplay: string | null;
    inlineDisplay: string;
    inlineDisplayPriority: string;
    wasInert: boolean;
    completions: Set<PresenceCompletion>;
}

const presenceHolds = new WeakMap<Element, PresenceHold>();
const presenceEnterRequests = new WeakMap<Element, boolean>();
const completedHiddenExits = new WeakSet<Element>();
const handledVisibility = new WeakMap<Element, boolean>();

const consumeCompletedHiddenExit = (element: Element): boolean => completedHiddenExits.delete(element);
const consumeHandledVisibility = (element: HTMLElement): boolean => {
    const hidden = handledVisibility.get(element);
    handledVisibility.delete(element);
    return hidden === element.hidden;
};
const requestPresenceEnter = (element: Element, animate = true): void => {
    presenceEnterRequests.set(element, animate);
};

const consumePresenceEnterRequest = (element: Element): boolean | undefined => {
    const requested = presenceEnterRequests.get(element);
    presenceEnterRequests.delete(element);
    return requested;
};

const isPresenceExiting = (element: Element): boolean => presenceHolds.has(element);
const hasPresenceExitCompletion = (element: HTMLElement): boolean => (presenceHolds.get(element)?.completions.size ?? 0) > 0;

const findExitingAncestor = (element: HTMLElement): HTMLElement | null => {
    const ancestor = element.parentElement?.closest(PRESENCE_EXITING_SELECTOR) ?? null;
    return ancestor instanceof HTMLElement && presenceHolds.has(ancestor) ? ancestor : null;
};

const reconcilePresenceExit = (element: HTMLElement, source: HTMLElement | null): void => {
    const hold = presenceHolds.get(element);
    if (!hold) return;
    if (source) {
        hold.inlineDisplay = source.style.getPropertyValue('display');
        hold.inlineDisplayPriority = source.style.getPropertyPriority('display');
        hold.wasInert = source.inert;
    }
    if (hold.heldDisplay && (element.style.getPropertyValue('display') !== hold.heldDisplay || element.style.getPropertyPriority('display') !== 'important')) element.style.setProperty('display', hold.heldDisplay, 'important');
    if (!element.inert) element.inert = true;
    if (element.getAttribute(PRESENCE_STATE_ATTRIBUTE) !== PRESENCE_EXITING_STATE) element.setAttribute(PRESENCE_STATE_ATTRIBUTE, PRESENCE_EXITING_STATE);
};

const applyPresenceHold = (element: HTMLElement, heldDisplay: string | null): PresenceHold => {
    const hold: PresenceHold = {
        heldDisplay,
        inlineDisplay: element.style.getPropertyValue('display'),
        inlineDisplayPriority: element.style.getPropertyPriority('display'),
        wasInert: element.inert,
        completions: new Set()
    };
    presenceHolds.set(element, hold);
    reconcilePresenceExit(element, null);
    return hold;
};

const releasePresenceHold = (element: HTMLElement, hold: PresenceHold): void => {
    presenceHolds.delete(element);
    if (hold.heldDisplay) {
        if (hold.inlineDisplay) {
            element.style.setProperty('display', hold.inlineDisplay, hold.inlineDisplayPriority);
        } else {
            element.style.removeProperty('display');
        }
    }
    element.inert = hold.wasInert;
    element.removeAttribute(PRESENCE_STATE_ATTRIBUTE);
};

const settlePresenceExit = (element: HTMLElement, hold: PresenceHold): void => {
    if (presenceHolds.get(element) !== hold) {
        return;
    }
    releasePresenceHold(element, hold);
    hold.completions.forEach((complete) => complete(element));
    if (element.hidden || element.classList.contains(CSS_CLASSES.HIDDEN)) completedHiddenExits.add(element);
};

const runPresenceExitAnimation = (element: HTMLElement, hold: PresenceHold, options: PresenceOpacityOptions): void => {
    const animation = animatePresenceExit(element, false, options);
    if (!animation) {
        settlePresenceExit(element, hold);
        return;
    }
    const settleCancelledExit = (): void => {
        settlePresenceExit(element, hold);
    };
    animation.addEventListener('cancel', settleCancelledExit, { once: true });
    animation.addEventListener(
        'finish',
        () => {
            settlePresenceExit(element, hold);
            animation.cancel();
        },
        { once: true }
    );
};

const exitWithPresence = (element: HTMLElement, heldDisplay: string | null, complete: PresenceCompletion | null, options: PresenceOpacityOptions = {}): void => {
    validatePresenceOpacityOptions(options);
    const existing = presenceHolds.get(element);
    if (existing) {
        if (complete) {
            existing.completions.add(complete);
        }
        return;
    }
    const hold = applyPresenceHold(element, heldDisplay);
    if (complete) {
        hold.completions.add(complete);
    }
    runPresenceExitAnimation(element, hold, options);
};
const revivePresence = (element: HTMLElement): void => {
    const hold = presenceHolds.get(element);
    if (!hold) {
        return;
    }
    releasePresenceHold(element, hold);
};

const prepareEnterWithPresence = (element: HTMLElement, animate: boolean, visualOnly = false): (() => Animation | null) => {
    completedHiddenExits.delete(element);
    revivePresence(element);
    if (animate && !findExitingAncestor(element)) {
        return preparePresenceEnter(element, visualOnly);
    }
    return () => {
        stopPresenceAnimation(element);
        return null;
    };
};

interface PresenceHiddenOptions {
    readonly animate?: boolean;
    readonly visualOnly?: boolean;
    readonly wrap?: (change: () => void) => void;
}

const setPresenceHidden = (element: HTMLElement, hidden: boolean, options: PresenceHiddenOptions = {}): void => {
    const animate = options.animate ?? true;
    const visualOnly = options.visualOnly ?? false;
    const applyChange = (change: () => void): void => (animate && options.wrap ? options.wrap(change) : change());
    const commitHidden = (value: boolean): void => {
        if (element.hidden === value) return;
        if (element.isConnected) handledVisibility.set(element, value);
        element.hidden = value;
    };
    const exiting = isPresenceExiting(element);
    if (!hidden) {
        if (!element.hidden && !exiting) return;
        applyChange(() => {
            commitHidden(false);
            prepareEnterWithPresence(element, animate, visualOnly)();
        });
        return;
    }
    if (!animate) {
        if (!element.hidden || exiting) prepareEnterWithPresence(element, false, visualOnly)();
        commitHidden(true);
        return;
    }
    if (element.hidden || exiting) return;
    exitWithPresence(element, null, () => applyChange(() => commitHidden(true)));
};

export { reconcilePresenceExit, PRESENCE_EXITING_SELECTOR, consumeCompletedHiddenExit, consumeHandledVisibility, consumePresenceEnterRequest, exitWithPresence, hasPresenceExitCompletion, isPresenceExiting, prepareEnterWithPresence, requestPresenceEnter, setPresenceHidden };
export type { PresenceHiddenOptions };
