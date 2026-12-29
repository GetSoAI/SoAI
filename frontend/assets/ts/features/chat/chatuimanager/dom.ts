/* SoAI - Chat UI manager DOM contracts [frontend/assets/ts/features/chat/chatuimanager/dom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isConversationTransitionActive } from '@features/chat/chatuimanager/conversationTransition.ts';
import { CSS_CLASSES } from '@core/cssConstants.ts';
import { measureScrollEdges } from '@core/dom/scrollGeometry.ts';
import { scrollElementIntoView } from '@core/scroll.ts';
import { isFunction } from '@core/typeGuards.ts';
import { syncUserInputRequired } from '@features/chat/elicitation/ChatElicitationPreview.ts';
import { CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import { cancelUserScrollReveal, completeUserScrollReveal, disposeAutoScrollLockRuntime, requestAnimatedAutoScrollFollow, revealNativeUserScroll, markUserScrollIntent, setupAutoScrollLockRuntime, syncAutoScrollLockAttribute, syncAutoScrollStateFromScroll } from '@features/chat/chatuimanager/autoScrollLockRuntime.ts';
import { beginConversationScrollRestore, cancelActiveConversationScrollRestore, captureCurrentConversationScrollSnapshot, isConversationScrollRestoreActive } from '@features/chat/chatuimanager/conversationScrollRestoration.ts';
import { clearTimer } from '@features/chat/chatuimanager/state.ts';
import { createMobileAvatarFloatingRuntime } from '@features/chat/chatuimanager/mobileAvatarFloatingRuntime.ts';
import type { ChatUIManagerContext, ElementSelectorKey } from '@features/chat/chatuimanager/types.ts';
import { syncInputWrapperScrollState } from '@features/chat/chatuimanager/scrollState.ts';
import { resolveMainTimelineBottom, isMainTimelineAtBottom, isMainTimelineAutoScrollLocked, isMainTimelineMeasurementAtBottom, measureMainTimelineScroll, writeMainTimelineScrollTop, type MainTimelineScrollMeasurement } from '@features/chat/mainTimelineScroll.ts';
import { isReadingPositionHeld } from '@features/chat/chatuimanager/readingPositionReflow.ts';

export function getElement(context: ChatUIManagerContext, key: ElementSelectorKey): HTMLElement | null {
    const cached = context.state.elementCache[key];
    if (cached instanceof HTMLElement && cached.isConnected) {
        return cached;
    }

    const selector = context.elementSelectors[key];
    if (!selector) {
        return null;
    }

    const direct = context.dependencies.optionalUI(selector);
    if (direct instanceof HTMLElement) {
        context.state.elementCache[key] = direct;
        return direct;
    }

    const doc = context.dependencies.dom.getDocument();
    const inBody = context.dependencies.optionalUI(selector, doc.body);
    const resolved = inBody instanceof HTMLElement ? inBody : null;
    context.state.elementCache[key] = resolved;
    return resolved;
}

export function getComposerInput(context: ChatUIManagerContext): HTMLElement | null {
    const input = getElement(context, 'input');
    const surface = input?.closest('.chat-main-container[data-people]');
    if (!surface) return input;
    const active = context.dependencies.optionalUI('textarea[data-private]', surface);
    return active instanceof HTMLTextAreaElement ? active : null;
}

export function isAnyElementShown(context: ChatUIManagerContext, keys: readonly ElementSelectorKey[]): boolean {
    return keys.some((key) => {
        const element = getElement(context, key);
        return element !== null && !element.classList.contains(CSS_CLASSES.HIDDEN);
    });
}

export function setElementVisibility(context: ChatUIManagerContext, key: ElementSelectorKey, shouldShow: boolean): void {
    const element = getElement(context, key);
    if (!element) {
        return;
    }

    context.dependencies.toggleClassName(element, CSS_CLASSES.HIDDEN, !shouldShow);
    context.dependencies.updateAttribute(element, 'aria-hidden', shouldShow ? 'false' : 'true');

    if (key === 'toolApprovalPreview' || key === 'askUserPreview' || key === 'secretPromptPreview') syncUserInputRequired(context.dependencies);
    context.state.chatChromeVisibilityRuntime?.sync();
}

export function updateMicrophoneAvailability(context: ChatUIManagerContext): void {
    const hasRecordingSupport = isFunction(navigator?.mediaDevices?.getUserMedia);
    const micCandidates = context.dependencies.queryUI(CHAT_SELECTORS.MICROPHONE_BTN);
    if (micCandidates.length === 0) {
        return;
    }
    for (const candidate of micCandidates) {
        if (!(candidate instanceof HTMLButtonElement)) {
            continue;
        }
        context.dependencies.updateProperty(candidate, 'disabled', !hasRecordingSupport);
    }
}

const MESSAGE_WINDOW_EDGE_THRESHOLD_PX = 96;

function disposeScrollListener(context: ChatUIManagerContext): void {
    context.state.scrollDebounceHandler?.cancel?.();
    context.state.scrollDebounceHandler = null;
    context.state.scrollListenerDisposer?.();
    context.state.scrollListenerDisposer = null;
    context.state.scrollListenerMessagesArea = null;
}

const requestMessageWindowAtEdge = (context: ChatUIManagerContext, measurement: MainTimelineScrollMeasurement, includeNewer: boolean): void => {
    if (isConversationTransitionActive(context)) return;
    const edges = measureScrollEdges({ position: measurement.scrollTop, extent: measurement.scrollHeight, viewport: measurement.clientHeight, tolerance: MESSAGE_WINDOW_EDGE_THRESHOLD_PX });
    if (edges.atStart) context.dependencies.drafts.requestMessageWindow('before');
    else if (includeNewer && edges.atEnd) context.dependencies.drafts.requestMessageWindow('after');
};

export function setupScrollListener(context: ChatUIManagerContext): void {
    const messagesArea = getElement(context, 'messagesArea');
    if (!(messagesArea instanceof HTMLElement)) {
        return;
    }
    const messagesRootCandidate = context.dependencies.optionalUI(CHAT_SELECTORS.MESSAGES, messagesArea);
    if (!(messagesRootCandidate instanceof HTMLElement)) {
        throw new Error('Chat messages timeline is required for scroll state');
    }
    const messagesRoot = messagesRootCandidate;

    if (context.state.scrollListenerDisposer && context.state.scrollListenerMessagesArea === messagesArea && messagesArea.isConnected) {
        setupAutoScrollLockRuntime(context, messagesArea, messagesRoot, (measurement) => scrollToBottom(context, measurement));
        return;
    }
    disposeScrollListener(context);
    disposeAutoScrollLockRuntime(context);

    const updateAutoScrollState = (measurement: MainTimelineScrollMeasurement): boolean => {
        if (isReadingPositionHeld(messagesArea) && !context.state.autoScrollUserIntentActive) return false;
        let restoredPosition = false;
        syncAutoScrollStateFromScroll(context, messagesArea, isMainTimelineMeasurementAtBottom(measurement), () => {
            if (requestAnimatedAutoScrollFollow(messagesArea)) return;
            scrollToBottom(context, measurement);
            restoredPosition = true;
        });
        return restoredPosition;
    };

    const syncWrapperState = (): void => {
        syncInputWrapperScrollState(context);
    };

    const debouncedHandler = context.dependencies.runtime.createDebouncedHandler(syncWrapperState, 100);
    const avatarFloatingRuntime = createMobileAvatarFloatingRuntime(messagesArea, messagesRoot, context.dependencies.owner);
    const handleScroll = (): void => {
        const chromeMeasurement = context.state.chatChromeVisibilityRuntime?.observeScroll();
        if (isConversationScrollRestoreActive(context)) return;
        const measurement = chromeMeasurement ?? measureMainTimelineScroll(messagesArea);
        const restoredPosition = updateAutoScrollState(measurement);
        requestMessageWindowAtEdge(context, measurement, true);
        captureCurrentConversationScrollSnapshot(context, restoredPosition ? undefined : measurement);
        avatarFloatingRuntime.schedule();
        debouncedHandler();
    };

    context.state.scrollDebounceHandler = debouncedHandler;
    const scrollDisposer = context.dependencies.runtime.on(messagesArea, 'scroll', handleScroll);
    context.state.scrollListenerDisposer = () => {
        scrollDisposer();
        avatarFloatingRuntime.dispose();
    };
    context.state.scrollListenerMessagesArea = messagesArea;
    updateAutoScrollState(measureMainTimelineScroll(messagesArea));
    setupAutoScrollLockRuntime(context, messagesArea, messagesRoot, (measurement) => scrollToBottom(context, measurement));
    syncInputWrapperScrollState(context);
    avatarFloatingRuntime.syncImmediately();
}

export const requestMessageWindowAtCurrentEdge = (context: ChatUIManagerContext, includeNewer: boolean): void => {
    if (isConversationScrollRestoreActive(context)) return;
    const messagesArea = getElement(context, 'messagesArea');
    if (!(messagesArea instanceof HTMLElement)) {
        return;
    }
    requestMessageWindowAtEdge(context, measureMainTimelineScroll(messagesArea), includeNewer);
};

export function requestOlderMessagesIfAtTop(context: ChatUIManagerContext): void {
    if (isConversationScrollRestoreActive(context)) return;
    if (context.state.olderMessagesRequestTimer !== null) {
        return;
    }
    context.state.olderMessagesRequestTimer = context.dependencies.runtime.setTimer(() => {
        context.state.olderMessagesRequestTimer = null;
        requestMessageWindowAtCurrentEdge(context, false);
    }, 100);
}

export function scrollToBottom(context: ChatUIManagerContext, measured?: MainTimelineScrollMeasurement): void {
    if (isConversationScrollRestoreActive(context)) return;
    const messagesArea = getElement(context, 'messagesArea');
    if (!(messagesArea instanceof HTMLElement)) {
        return;
    }

    if (measured === undefined && requestAnimatedAutoScrollFollow(messagesArea)) return;
    context.state.autoScrollUserIntentActive = false;
    const lockIsStable = context.state.autoScrollEnabled && isMainTimelineAutoScrollLocked(messagesArea);
    const measurement = measured ?? measureMainTimelineScroll(messagesArea);
    const scrollTop = writeMainTimelineScrollTop(messagesArea, resolveMainTimelineBottom(measurement), measurement.scrollTop);
    if (context.state.autoScrollEnabled && !lockIsStable) {
        syncAutoScrollLockAttribute(context, messagesArea);
    }
    captureCurrentConversationScrollSnapshot(context, lockIsStable ? { ...measurement, scrollTop } : undefined);
}

export function forceScrollToBottom(context: ChatUIManagerContext, behavior: ScrollBehavior = 'instant'): void {
    if (behavior === 'smooth') {
        const messagesArea = getElement(context, 'messagesArea');
        if (messagesArea instanceof HTMLElement) {
            beginConversationScrollRestore(
                context,
                messagesArea,
                (cancelled) => {
                    if (!cancelled) forceScrollToBottom(context, 'auto');
                },
                'bottom'
            );
        }
        return;
    }
    if (isConversationScrollRestoreActive(context)) return;
    context.state.failedConversationScrollRestoreConversationId = null;
    cancelUserScrollReveal(context);
    context.state.autoScrollEnabled = true;
    const messagesArea = getElement(context, 'messagesArea');
    syncAutoScrollLockAttribute(context, messagesArea);
    if (messagesArea !== null) scrollToBottom(context, behavior === 'auto' ? undefined : measureMainTimelineScroll(messagesArea));
    syncInputWrapperScrollState(context);
}

export function setAutoScrollEnabled(context: ChatUIManagerContext, enabled: boolean): void {
    if (isConversationScrollRestoreActive(context)) return;
    cancelUserScrollReveal(context);
    context.state.autoScrollEnabled = enabled;
    if (enabled) {
        context.state.autoScrollUserIntentActive = false;
    }
    syncAutoScrollLockAttribute(context, getElement(context, 'messagesArea'));
    syncInputWrapperScrollState(context);
}

export function isAutoScrollEnabled(context: ChatUIManagerContext): boolean {
    return context.state.autoScrollEnabled;
}

export function shouldAutoScrollAfterContentUpdate(context: ChatUIManagerContext): boolean {
    if (context.state.autoScrollRevealPendingDeparture) return false;
    const messagesArea = getElement(context, 'messagesArea');
    if (!(messagesArea instanceof HTMLElement)) {
        return true;
    }

    return isMainTimelineAutoScrollLocked(messagesArea) || isMainTimelineAtBottom(messagesArea);
}

export function prepareUserScrollReveal(context: ChatUIManagerContext): () => void {
    markUserScrollIntent(context);
    context.state.conversationScrollRestoreGeneration += 1;
    context.state.pendingConversationScrollRestoreConversationId = null;
    cancelActiveConversationScrollRestore(context, true);
    clearTimer(context, context.state.scrollTimer);
    context.state.scrollTimer = null;
    const messagesArea = getElement(context, 'messagesArea');
    context.state.autoScrollRevealPendingDeparture = messagesArea !== null && isMainTimelineAtBottom(messagesArea);
    context.state.autoScrollEnabled = false;
    syncAutoScrollLockAttribute(context, messagesArea);
    syncInputWrapperScrollState(context);
    const generation = context.state.conversationScrollRestoreGeneration;
    return () => completeUserScrollReveal(context, generation);
}

export function revealElementFromUserAction(context: ChatUIManagerContext, target: Element | null, options: ScrollIntoViewOptions = {}): void {
    if (!target || !isFunction(target.scrollIntoView)) {
        return;
    }
    prepareUserScrollReveal(context);
    revealNativeUserScroll(context, target, options);
}

export function scrollIntoView(target: Element | null, options: ScrollIntoViewOptions = {}): void {
    if (!target || !isFunction(target.scrollIntoView)) {
        return;
    }

    scrollElementIntoView(target, options);
}
