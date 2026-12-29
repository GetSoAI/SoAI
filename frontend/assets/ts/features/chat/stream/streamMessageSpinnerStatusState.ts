/* SoAI - Chat feature stream message spinner status state [frontend/assets/ts/features/chat/stream/streamMessageSpinnerStatusState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createDocumentScopedStringKeyMap } from '@core/dom/documentScopedStringKeyMap.ts';
import { clearCheckpointTimer } from '@features/chat/stream/fadingTextScheduler.ts';
import type { ChatStreamStatusMessagesTranslationKey } from '@core/i18n/translationkeys/chat/stream__statusMessages.generated.ts';

const STREAM_SPINNER_VISIBILITY_DELAY_MS = 15_000;

interface SpinnerStatusState {
    messageId: string;
    messageRoot: HTMLElement | null;
    statusElement: HTMLElement | null;
    labelElement: HTMLElement | null;
    textElement: HTMLElement | null;
    actionsElement: HTMLElement | null;
    spinnerElement: HTMLElement | null;
    view: Window | null;
    visibilityRevealAtServerMs: number;
    visibilityRevealDelayElapsed: boolean;
    visibilityRevealTimer: number | null;
    scheduledVisibilityRevealAtServerMs: number | null;
    visibilityFadeTimer: number | null;
    visibilityRevealFrame: number | null;
    visibilityTransitionSequence: number;
    firstRevealCleanupTimer: number | null;
    placeholderRotationTimer: number | null;
    terminalTransitionActive: boolean;
    pendingSettledActions: (() => void) | null;
    checkpointTimer: number | null;
    disposeWaitReactivation: (() => void) | null;
    nextCheckpointAt: number;
    lastStatusTextTransitionStartedAtMs: number;
    placeholderKey: ChatStreamStatusMessagesTranslationKey;
    displayedOverrideActive: boolean;
    lastShownText: string;
    lastReconcileSignature: string;
    hasRevealedOnce: boolean;
}

type SpinnerStatusStateMap = Map<string, SpinnerStatusState>;

const stateByDocument = createDocumentScopedStringKeyMap<SpinnerStatusState>();

const clearStateTimers = (state: SpinnerStatusState): void => {
    clearCheckpointTimer(state);
    state.disposeWaitReactivation?.();
    state.disposeWaitReactivation = null;
    state.visibilityTransitionSequence += 1;
    if (state.visibilityRevealFrame !== null && state.view !== null) {
        state.view.cancelAnimationFrame(state.visibilityRevealFrame);
    }
    state.visibilityRevealFrame = null;
    if (state.visibilityRevealTimer !== null && state.view !== null) {
        state.view.clearTimeout(state.visibilityRevealTimer);
        state.visibilityRevealTimer = null;
    }
    state.scheduledVisibilityRevealAtServerMs = null;
    if (state.visibilityFadeTimer !== null && state.view !== null) {
        state.view.clearTimeout(state.visibilityFadeTimer);
        state.visibilityFadeTimer = null;
    }
    if (state.firstRevealCleanupTimer !== null && state.view !== null) {
        state.view.clearTimeout(state.firstRevealCleanupTimer);
        state.firstRevealCleanupTimer = null;
    }
    if (state.placeholderRotationTimer !== null && state.view !== null) {
        state.view.clearTimeout(state.placeholderRotationTimer);
    }
    state.placeholderRotationTimer = null;
};

const createSpinnerStatusState = (inputArguments: { messageId: string; messageRoot: HTMLElement; statusElement: HTMLElement; labelElement: HTMLElement; textElement: HTMLElement; actionsElement: HTMLElement; spinnerElement: HTMLElement | null; view: Window; visibilityRevealAtServerMs: number; placeholderKey: ChatStreamStatusMessagesTranslationKey; lastShownText: string }): SpinnerStatusState => {
    return {
        messageId: inputArguments.messageId,
        messageRoot: inputArguments.messageRoot,
        statusElement: inputArguments.statusElement,
        labelElement: inputArguments.labelElement,
        textElement: inputArguments.textElement,
        actionsElement: inputArguments.actionsElement,
        spinnerElement: inputArguments.spinnerElement,
        view: inputArguments.view,
        visibilityRevealAtServerMs: inputArguments.visibilityRevealAtServerMs,
        visibilityRevealDelayElapsed: false,
        visibilityRevealTimer: null,
        scheduledVisibilityRevealAtServerMs: null,
        visibilityFadeTimer: null,
        visibilityRevealFrame: null,
        visibilityTransitionSequence: 0,
        firstRevealCleanupTimer: null,
        placeholderRotationTimer: null,
        terminalTransitionActive: false,
        pendingSettledActions: null,
        checkpointTimer: null,
        disposeWaitReactivation: null,
        nextCheckpointAt: 0,
        lastStatusTextTransitionStartedAtMs: -1,
        placeholderKey: inputArguments.placeholderKey,
        displayedOverrideActive: false,
        lastShownText: inputArguments.lastShownText,
        lastReconcileSignature: '',
        hasRevealedOnce: false
    };
};

const getRuntimeStateByMessageId = (documentRef: Document, messageId: string): SpinnerStatusState | undefined => {
    const state = stateByDocument.get(documentRef, messageId);
    return state ? state : undefined;
};

const setRuntimeStateByMessageId = (documentRef: Document, messageId: string, state: SpinnerStatusState): void => {
    stateByDocument.set(documentRef, messageId, state);
};

const removeRuntimeStateByMessageId = (documentRef: Document, messageId: string): void => {
    stateByDocument.delete(documentRef, messageId);
};

const getRuntimeStateByMessageIdMap = (documentRef: Document): SpinnerStatusStateMap => stateByDocument.requireMap(documentRef);

const clearRuntimeStateByDocument = (documentRef: Document): void => {
    stateByDocument.clear(documentRef);
};

export { clearRuntimeStateByDocument, clearStateTimers, createSpinnerStatusState, getRuntimeStateByMessageId, getRuntimeStateByMessageIdMap, removeRuntimeStateByMessageId, setRuntimeStateByMessageId };
export type { SpinnerStatusState, SpinnerStatusStateMap };
export { STREAM_SPINNER_VISIBILITY_DELAY_MS };
