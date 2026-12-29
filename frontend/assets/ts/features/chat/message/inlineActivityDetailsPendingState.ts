/* SoAI - Chat feature inline activity details pending state [frontend/assets/ts/features/chat/message/inlineActivityDetailsPendingState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { cancelInlineActivityMediaReadiness, prepareInlineActivityMediaReadiness } from '@features/chat/message/inlineActivityMediaReadiness.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { dom } from '@core/dom/dom.ts';
import { i18n } from '@core/i18n/index.ts';
import { getTooltipText, setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { buildInlineActivityDetailsDomKey } from '@features/chat/message/inlineActivityDetailsLifecycle.ts';
import { INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE, resolveDirectInlineActivityDetailsRoot } from '@features/chat/message/inlineActivityDetailsIdentity.ts';
import { cancelInlineActivityDetailsMotion, openInlineActivityDetailsWithMotion, showInlineActivityHeaderActions } from '@features/chat/message/inlineActivityDetailsMotion.ts';
import { patchInlineActivityLayoutWithMotion } from '@features/chat/message/messageview/inlineActivityLayoutMotion.ts';
import { followInlineActivityDetailsOpeningBottom, revealInlineActivityInConversation } from '@features/chat/message/inlineActivityDetailsOpeningScroll.ts';

const INLINE_ACTIVITY_DETAILS_OPEN_PENDING_ATTRIBUTE = 'data-details-open-pending';
const INLINE_ACTIVITY_DETAILS_LOADING_ATTRIBUTE = 'data-details-loading';
const INLINE_ACTIVITY_DETAILS_LOADING_SPINNER_CLASS = 'inline-activity-details-loading-spinner';
const INLINE_ACTIVITY_CLOSE_BUTTON_SELECTOR = ':scope > .inline-activity-header > .inline-activity-close-button';
const INLINE_ACTIVITY_DETAILS_LOADING_DELAY_MS = 250;
const INLINE_ACTIVITY_DETACHED_CLEANUP_DELAY_MS = 250;

interface PendingInlineActivityDetailsState {
    activity: HTMLElement | null;
    cleanupTimer: number | null;
    loadingTimer: number | null;
    loadingDelayElapsed: boolean;
    closeButtonAriaLabel: string | null;
    closeButtonTooltip: string | null;
    closeButtonAttributesCaptured: boolean;
}

const pendingStateByActivityKey = new Map<string, PendingInlineActivityDetailsState>();

const resolveCloseButton = (activity: HTMLElement): HTMLButtonElement | null => {
    const button = dom.resolve(INLINE_ACTIVITY_CLOSE_BUTTON_SELECTOR, activity);
    return button instanceof HTMLButtonElement ? button : null;
};

const closeButtonHasLoadingSpinner = (button: HTMLButtonElement): boolean => {
    return dom.resolve(`:scope > .${INLINE_ACTIVITY_DETAILS_LOADING_SPINNER_CLASS}.loading-spinner`, button) !== null;
};

const createPendingState = (): PendingInlineActivityDetailsState => ({
    activity: null,
    cleanupTimer: null,
    loadingTimer: null,
    loadingDelayElapsed: false,
    closeButtonAriaLabel: null,
    closeButtonTooltip: null,
    closeButtonAttributesCaptured: false
});

const resolvePendingStateKey = (activity: HTMLElement): string | null => buildInlineActivityDetailsDomKey(activity);

const resolvePendingState = (activity: HTMLElement): PendingInlineActivityDetailsState => {
    const key = resolvePendingStateKey(activity);
    if (key === null) {
        return createPendingState();
    }
    const existing = pendingStateByActivityKey.get(key);
    if (existing) {
        return existing;
    }
    const created = createPendingState();
    pendingStateByActivityKey.set(key, created);
    return created;
};

const clearCleanupTimer = (activity: HTMLElement, state: PendingInlineActivityDetailsState): void => {
    if (state.cleanupTimer === null) return;
    activity.ownerDocument.defaultView?.clearTimeout(state.cleanupTimer);
    state.cleanupTimer = null;
};

const clearLoadingTimer = (activity: HTMLElement, state: PendingInlineActivityDetailsState): void => {
    if (state.loadingTimer === null) return;
    activity.ownerDocument.defaultView?.clearTimeout(state.loadingTimer);
    state.loadingTimer = null;
};

const captureCloseButtonState = (button: HTMLButtonElement, state: PendingInlineActivityDetailsState): void => {
    state.closeButtonAriaLabel = button.getAttribute('aria-label');
    state.closeButtonTooltip = getTooltipText(button);
    state.closeButtonAttributesCaptured = true;
};

const restoreCloseButton = (activity: HTMLElement, state: PendingInlineActivityDetailsState): void => {
    const button = resolveCloseButton(activity);
    if (!(button instanceof HTMLButtonElement)) {
        state.closeButtonAriaLabel = null;
        state.closeButtonTooltip = null;
        state.closeButtonAttributesCaptured = false;
        return;
    }
    dom.resolve(`:scope > .${INLINE_ACTIVITY_DETAILS_LOADING_SPINNER_CLASS}.loading-spinner`, button)?.remove();
    const closeLabel = i18n.t('common.close');
    const ariaLabel = state.closeButtonAttributesCaptured ? state.closeButtonAriaLabel : closeLabel;
    const tooltip = state.closeButtonAttributesCaptured ? state.closeButtonTooltip : closeLabel;
    syncAttributeValue(button, 'aria-label', ariaLabel);
    if (getTooltipText(button) !== tooltip) setTooltipText(button, tooltip);
    state.closeButtonAriaLabel = null;
    state.closeButtonTooltip = null;
    state.closeButtonAttributesCaptured = false;
};

const renderLoadingSpinner = (button: HTMLButtonElement): void => {
    if (closeButtonHasLoadingSpinner(button)) {
        return;
    }
    const documentRef = button.ownerDocument;
    const spinner = documentRef.createElement('span');
    spinner.className = `loading-spinner ${INLINE_ACTIVITY_DETAILS_LOADING_SPINNER_CLASS}`;
    spinner.setAttribute('aria-hidden', 'true');
    button.appendChild(spinner);
};

const showInlineActivityDetailsLoading = (activity: HTMLElement): void => {
    const state = resolvePendingState(activity);
    if (!state.loadingDelayElapsed || activity.getAttribute(INLINE_ACTIVITY_DETAILS_OPEN_PENDING_ATTRIBUTE) !== 'true') {
        return;
    }
    const button = resolveCloseButton(activity);
    if (!(button instanceof HTMLButtonElement)) {
        return;
    }
    if (!closeButtonHasLoadingSpinner(button)) {
        captureCloseButtonState(button, state);
    }
    setPresenceHidden(button, false, { animate: false });
    const loadingLabel = i18n.t('common.loading');
    syncAttributeValue(button, 'aria-label', loadingLabel);
    if (getTooltipText(button) !== loadingLabel) setTooltipText(button, loadingLabel);
    syncAttributeValue(activity, INLINE_ACTIVITY_DETAILS_LOADING_ATTRIBUTE, 'true');
    renderLoadingSpinner(button);
};

const scheduleInlineActivityDetailsLoading = (activity: HTMLElement, state: PendingInlineActivityDetailsState): void => {
    const view = activity.ownerDocument.defaultView;
    if (view === null) return;
    state.loadingTimer = view.setTimeout(() => {
        state.loadingTimer = null;
        state.loadingDelayElapsed = true;
        if (state.activity !== activity || !activity.isConnected) return;
        showInlineActivityDetailsLoading(activity);
    }, INLINE_ACTIVITY_DETAILS_LOADING_DELAY_MS);
};

const beginInlineActivityDetailsPendingState = (activity: HTMLElement): void => {
    const key = resolvePendingStateKey(activity);
    const state = resolvePendingState(activity);
    clearCleanupTimer(activity, state);
    clearLoadingTimer(activity, state);
    state.activity = activity;
    state.loadingDelayElapsed = false;
    patchInlineActivityLayoutWithMotion(
        activity,
        () => {
            const changed = syncAttributeValue(activity, INLINE_ACTIVITY_DETAILS_OPEN_PENDING_ATTRIBUTE, 'true');
            showInlineActivityHeaderActions(activity);
            showInlineActivityDetailsLoading(activity);
            return changed;
        },
        { captureHeaderChildren: true }
    );
    scheduleInlineActivityDetailsLoading(activity, state);
    const view = activity.ownerDocument.defaultView;
    if (view !== null && key !== null) {
        state.cleanupTimer = view.setTimeout(() => {
            if (pendingStateByActivityKey.get(key) !== state || state.activity !== activity) return;
            state.cleanupTimer = null;
            if (!activity.isConnected) pendingStateByActivityKey.delete(key);
        }, INLINE_ACTIVITY_DETACHED_CLEANUP_DELAY_MS);
    }
};

const ensureInlineActivityDetailsPendingState = (activity: HTMLElement): void => {
    const key = resolvePendingStateKey(activity);
    const state = key === null ? null : (pendingStateByActivityKey.get(key) ?? null);
    const isPending = activity.getAttribute(INLINE_ACTIVITY_DETAILS_OPEN_PENDING_ATTRIBUTE) === 'true';
    const isLoading = activity.getAttribute(INLINE_ACTIVITY_DETAILS_LOADING_ATTRIBUTE) === 'true';
    if (state !== null && state.activity === activity && isPending) {
        return;
    }
    if (isPending && isLoading) activity.removeAttribute(INLINE_ACTIVITY_DETAILS_LOADING_ATTRIBUTE);
    beginInlineActivityDetailsPendingState(activity);
};

const clearInlineActivityDetailsPendingState = (activity: HTMLElement): void => {
    const key = resolvePendingStateKey(activity);
    const registeredState = key === null ? null : (pendingStateByActivityKey.get(key) ?? null);
    const state = registeredState ?? createPendingState();
    patchInlineActivityLayoutWithMotion(activity, () => {
        const changed = activity.hasAttribute(INLINE_ACTIVITY_DETAILS_OPEN_PENDING_ATTRIBUTE);
        activity.removeAttribute(INLINE_ACTIVITY_DETAILS_OPEN_PENDING_ATTRIBUTE);
        activity.removeAttribute(INLINE_ACTIVITY_DETAILS_LOADING_ATTRIBUTE);
        return changed;
    });
    if (registeredState === null || state.activity === activity) {
        clearCleanupTimer(activity, state);
        clearLoadingTimer(activity, state);
        restoreCloseButton(activity, state);
        state.activity = null;
        state.loadingDelayElapsed = false;
    }
    if (key !== null && registeredState === state && state.activity === null) {
        pendingStateByActivityKey.delete(key);
    }
};

const openPreparedInlineActivityDetails = (activity: HTMLElement): void => {
    activity.removeAttribute(INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE);
    openInlineActivityDetailsWithMotion(
        activity,
        () => {
            syncAttributeValue(activity, 'data-collapsed', 'false');
            activity.removeAttribute('data-collapsing');
            clearInlineActivityDetailsPendingState(activity);
        },
        () => {
            revealInlineActivityInConversation(activity);
            const detailsRoot = resolveDirectInlineActivityDetailsRoot(activity);
            if (detailsRoot instanceof HTMLElement) {
                const followsRunningThinking = activity.classList.contains('inline-activity-type-thinking') && activity.classList.contains('inline-activity-status-running');
                if (followsRunningThinking) followInlineActivityDetailsOpeningBottom(detailsRoot);
                else detailsRoot.scrollTop = 0;
            }
        }
    );
};

const completeInlineActivityDetailsOpenState = (activity: HTMLElement): void => {
    const images = dom.resolveAll(':scope > .inline-activity-details img', activity);
    if (activity.getAttribute('data-collapsed') === 'true' && images.some((element) => element instanceof HTMLImageElement && !element.complete)) beginInlineActivityDetailsPendingState(activity);
    prepareInlineActivityMediaReadiness(activity, () => openPreparedInlineActivityDetails(activity));
};

const resetInlineActivityDetailsClosedState = (activity: HTMLElement): void => {
    cancelInlineActivityMediaReadiness(activity);
    activity.removeAttribute(INLINE_ACTIVITY_DETAILS_OPEN_REQUESTED_ATTRIBUTE);
    activity.removeAttribute('data-collapsing');
    syncAttributeValue(activity, 'data-collapsed', 'true');
    cancelInlineActivityDetailsMotion(activity);
    clearInlineActivityDetailsPendingState(activity);
};

const isInlineActivityDetailsPending = (activity: HTMLElement): boolean => activity.getAttribute(INLINE_ACTIVITY_DETAILS_OPEN_PENDING_ATTRIBUTE) === 'true';

const reapplyInlineActivityDetailsPendingChrome = (activity: HTMLElement): void => {
    const key = resolvePendingStateKey(activity);
    const state = key === null ? null : (pendingStateByActivityKey.get(key) ?? null);
    if (state === null && activity.getAttribute(INLINE_ACTIVITY_DETAILS_LOADING_ATTRIBUTE) !== 'true') {
        return;
    }
    if (activity.getAttribute(INLINE_ACTIVITY_DETAILS_OPEN_PENDING_ATTRIBUTE) === 'true') {
        showInlineActivityDetailsLoading(activity);
    }
};

export { INLINE_ACTIVITY_DETAILS_LOADING_ATTRIBUTE, INLINE_ACTIVITY_DETAILS_OPEN_PENDING_ATTRIBUTE, beginInlineActivityDetailsPendingState, clearInlineActivityDetailsPendingState, completeInlineActivityDetailsOpenState, ensureInlineActivityDetailsPendingState, isInlineActivityDetailsPending, reapplyInlineActivityDetailsPendingChrome, resetInlineActivityDetailsClosedState };
