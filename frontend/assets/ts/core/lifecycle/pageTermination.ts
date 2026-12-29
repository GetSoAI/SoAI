/* SoAI - Frontend page termination lifecycle state [frontend/assets/ts/core/lifecycle/pageTermination.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { bindEventGroup } from '@core/dom/eventBindingGroup.ts';
import { getEventHub } from '@core/environment/public.ts';
import { isObject } from '@core/typeGuards.ts';

let termination: Event | 'confirmed' | null = null;

const markPageTerminating = (): void => {
    termination = 'confirmed';
};

const isPageTerminating = (): boolean => termination !== null;

const isPersistedPageHideEvent = (event: Event): boolean => {
    if (!isObject(event)) {
        return false;
    }
    if (!('persisted' in event)) {
        return false;
    }
    return event.persisted === true;
};

const registerPageTerminationListeners = (): (() => void) => {
    const eventHub = getEventHub();
    let promptCheck: { event: Event; timer: ReturnType<typeof setTimeout> } | null = null;
    const cancelPromptCheck = (): void => {
        if (promptCheck !== null) clearTimeout(promptCheck.timer);
        promptCheck = null;
    };
    const settlePrompt = (): void => {
        if (promptCheck === null) return;
        const { event } = promptCheck;
        cancelPromptCheck();
        if (termination === event) termination = event.defaultPrevented ? null : 'confirmed';
    };
    const handleBeforeUnload = (event: Event): void => {
        cancelPromptCheck();
        termination = event;
        promptCheck = { event, timer: setTimeout(settlePrompt, 0) };
    };
    const handlePageHide = (event: Event): void => {
        cancelPromptCheck();
        if (isPersistedPageHideEvent(event)) {
            return;
        }
        markPageTerminating();
    };
    const handlePageShow = (event: Event): void => {
        if (isPersistedPageHideEvent(event)) {
            termination = null;
        }
    };
    const unbind = bindEventGroup([
        { target: eventHub, type: 'beforeunload', listener: handleBeforeUnload, options: { passive: true } },
        { target: eventHub, type: 'pagehide', listener: handlePageHide, options: { passive: true } },
        { target: eventHub, type: 'pageshow', listener: handlePageShow, options: { passive: true } }
    ]);
    return (): void => {
        settlePrompt();
        unbind();
    };
};

const resetPageTerminatingForTests = (): void => {
    termination = null;
};

export { isPageTerminating, isPersistedPageHideEvent, markPageTerminating, registerPageTerminationListeners, resetPageTerminatingForTests };
