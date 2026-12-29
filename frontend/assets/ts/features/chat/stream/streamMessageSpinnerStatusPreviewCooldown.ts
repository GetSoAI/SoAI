/* SoAI - Streaming spinner status preview cooldown reconciliation [frontend/assets/ts/features/chat/stream/streamMessageSpinnerStatusPreviewCooldown.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireNonNegativeIntegerAttribute } from '@core/dom/attributes.ts';
import { monotonicMs } from '@core/time/clock.ts';
import { clearCheckpointTimer, scheduleCheckpointTimer } from '@features/chat/stream/fadingTextScheduler.ts';
import { STREAM_SPINNER_PREVIEW_COOLDOWN_MS_ATTRIBUTE, STREAM_SPINNER_VISIBLE_ATTRIBUTE } from '@features/chat/stream/streamMessageSpinnerStatusAttributes.ts';
import type { SpinnerStatusState } from '@features/chat/stream/streamMessageSpinnerStatusState.ts';
import { applyStatusText, normalizeSpinnerStatusText } from '@features/chat/stream/streamMessageSpinnerStatusRuntimeTransition.ts';

const STATUS_PREVIEW_COOLDOWN_CONTEXT = 'Streaming spinner status preview';

const readPreviewCooldownMs = (actionsElement: HTMLElement, hasPreview: boolean): number => {
    if (!hasPreview || actionsElement.getAttribute('data-stream-spinner-writing') === 'true') {
        return 5_000;
    }
    const cooldownMs = requireNonNegativeIntegerAttribute(actionsElement, STREAM_SPINNER_PREVIEW_COOLDOWN_MS_ATTRIBUTE, STATUS_PREVIEW_COOLDOWN_CONTEXT);
    if (cooldownMs <= 0) {
        throw new Error('Streaming spinner status preview cooldown must be positive.');
    }
    return Math.max(5_000, cooldownMs);
};

const isStatusCurrentlyVisible = (actionsElement: HTMLElement): boolean => {
    return actionsElement.getAttribute(STREAM_SPINNER_VISIBLE_ATTRIBUTE) === 'true';
};

const markVisibleRealPreviewDisplayed = (state: SpinnerStatusState, actionsElement: HTMLElement, previewText: string | null, hasPreview: boolean): void => {
    if (!hasPreview || !previewText || !isStatusCurrentlyVisible(actionsElement)) {
        return;
    }
    if (state.lastShownText !== normalizeSpinnerStatusText(previewText)) {
        return;
    }
    if (state.lastStatusTextTransitionStartedAtMs < 0) {
        state.lastStatusTextTransitionStartedAtMs = monotonicMs();
    }
};

const reconcileRealPreviewText = (inputArguments: { state: SpinnerStatusState; actionsElement: HTMLElement; previewText: string; cooldownMs: number; onCheckpoint: () => void }): void => {
    const { state, actionsElement, previewText, cooldownMs, onCheckpoint } = inputArguments;
    const normalizedPreviewText = normalizeSpinnerStatusText(previewText);
    if (state.lastShownText === normalizedPreviewText) {
        clearCheckpointTimer(state);
        markVisibleRealPreviewDisplayed(state, actionsElement, previewText, true);
        return;
    }
    if (!isStatusCurrentlyVisible(actionsElement)) {
        clearCheckpointTimer(state);
        applyStatusText(state, previewText);
        state.lastStatusTextTransitionStartedAtMs = -1;
        return;
    }
    const nowMs = monotonicMs();
    const lastTransitionMs = state.lastStatusTextTransitionStartedAtMs;
    if (lastTransitionMs >= 0) {
        const nextAllowedAtMs = lastTransitionMs + cooldownMs;
        if (nowMs < nextAllowedAtMs) {
            state.nextCheckpointAt = nextAllowedAtMs;
            scheduleCheckpointTimer(state, onCheckpoint);
            return;
        }
    }
    clearCheckpointTimer(state);
    state.lastStatusTextTransitionStartedAtMs = nowMs;
    state.nextCheckpointAt = nowMs + cooldownMs;
    applyStatusText(state, previewText);
    scheduleCheckpointTimer(state, onCheckpoint);
};

const reconcileSpinnerStatusPreviewText = (inputArguments: { state: SpinnerStatusState; actionsElement: HTMLElement; previewText: string | null; hasPreview: boolean; onCheckpoint: () => void }): boolean => {
    const cooldownMs = readPreviewCooldownMs(inputArguments.actionsElement, inputArguments.hasPreview);
    if (!inputArguments.previewText) {
        clearCheckpointTimer(inputArguments.state);
        return false;
    }
    reconcileRealPreviewText({
        state: inputArguments.state,
        actionsElement: inputArguments.actionsElement,
        previewText: inputArguments.previewText,
        cooldownMs,
        onCheckpoint: inputArguments.onCheckpoint
    });
    return true;
};

export { markVisibleRealPreviewDisplayed, reconcileSpinnerStatusPreviewText };
