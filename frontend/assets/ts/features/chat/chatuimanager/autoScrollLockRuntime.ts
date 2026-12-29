/* SoAI - Chat feature auto scroll lock runtime [frontend/assets/ts/features/chat/chatuimanager/autoScrollLockRuntime.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { isPresentationOwnerFocused } from '@core/presentationOwner.ts';
import { isBoundedVerticalResizeGesture } from '@core/dom/boundedVerticalResize.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { prefersReducedMotion } from '@core/animations/prefersReducedMotion.ts';
import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { parsePositiveCssPixelValue } from '@core/dom/attributes.ts';
import { syncStyleProperty } from '@core/dom/patching.ts';
import { scrollReachesContainer } from '@core/dom/scrollInputTarget.ts';
import { scrollElementIntoView } from '@core/scroll.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { syncInputWrapperScrollState } from '@features/chat/chatuimanager/scrollState.ts';
import { measureLayoutBox, measureViewportTouchPoint } from '@core/layout/elementGeometry.ts';
import { CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import type { ChatUIManagerContext } from '@features/chat/chatuimanager/types.ts';
import { acquireMainTimelineCoordinator } from '@features/chat/mainTimelineCoordinator.ts';
import { resolveMainTimelineBottom, beginMainTimelineProgrammaticScroll, MAIN_TIMELINE_AUTO_SCROLL_LOCK_ATTRIBUTE, isMainTimelineAtBottom, isMainTimelineKeyboardScrollForArea, isMainTimelineAutoScrollLocked, measureMainTimelineScroll, writeMainTimelineScrollTop, type MainTimelineScrollMeasurement } from '@features/chat/mainTimelineScroll.ts';

const pendingNativeReveals = new WeakMap<ChatUIManagerContext, { generation: number; target: Element; options: ScrollIntoViewOptions; release: () => void; deadlineTimer: number }>();
const userReleaseDepartures = new WeakSet<ChatUIManagerContext>();
const animatedBottomFollowers = new WeakMap<HTMLElement, () => boolean>();
const NATIVE_REVEAL_DEADLINE_MS = 4000;
const BOTTOM_FOLLOW_EASING_MS = 42;
const BOTTOM_FOLLOW_MAX_FRAME_STEP_MS = 50;
const SCROLL_LAYOUT_TRANSITIONS: ReadonlySet<string> = new Set(['height', 'max-height', 'min-height', 'margin', 'margin-bottom', 'margin-top', 'padding', 'padding-bottom', 'padding-top', 'transform']);
const requestAnimatedAutoScrollFollow = (area: HTMLElement): boolean => animatedBottomFollowers.get(area)?.() ?? false;

const cancelUserScrollReveal = (context: ChatUIManagerContext): void => {
    context.state.autoScrollRevealPendingDeparture = false;
    userReleaseDepartures.delete(context);
    const reveal = pendingNativeReveals.get(context);
    pendingNativeReveals.delete(context);
    if (reveal !== undefined) {
        context.dependencies.runtime.clearTimer(reveal.deadlineTimer);
        reveal.release();
    }
};

const USER_SCROLL_LOCK_RELEASE_KEYS: ReadonlySet<string> = new Set<string>(['ArrowUp', 'Home', 'PageUp']);
const markUserScrollIntent = (context: ChatUIManagerContext): void => {
    cancelUserScrollReveal(context);
    context.state.autoScrollUserIntentActive = true;
    context.state.failedConversationScrollRestoreConversationId = null;
};

const releaseAutoScrollLockFromUserIntent = (context: ChatUIManagerContext, messagesArea: HTMLElement): void => {
    const departsBottom = (context.state.autoScrollEnabled || userReleaseDepartures.has(context)) && isMainTimelineAtBottom(messagesArea);
    markUserScrollIntent(context);
    if (departsBottom) {
        userReleaseDepartures.add(context);
        context.state.autoScrollRevealPendingDeparture = true;
    }
    if (!context.state.autoScrollEnabled) {
        return;
    }
    context.state.autoScrollEnabled = false;
    syncAutoScrollLockAttribute(context, messagesArea);
};

const isUpwardScrollKey = (event: KeyboardEvent): boolean => USER_SCROLL_LOCK_RELEASE_KEYS.has(event.key) || (event.key === ' ' && event.shiftKey);

const isMainTimelineUserScrollIntent = (event: Event, messagesArea: HTMLElement): boolean => {
    if (event.type === 'wheel') return !(event instanceof WheelEvent) || scrollReachesContainer(messagesArea, event.target, event.deltaY < 0 ? 'up' : 'down');
    if (event.type === 'touchstart') return scrollReachesContainer(messagesArea, event.target, null);
    if (event.type === 'pointerdown') return event.target === messagesArea || isBoundedVerticalResizeGesture(event);
    return isMainTimelineKeyboardScrollForArea(event, messagesArea) && scrollReachesContainer(messagesArea, event.target, isUpwardScrollKey(event) ? 'up' : 'down');
};

const handleScrollIntentKey = (context: ChatUIManagerContext, messagesArea: HTMLElement, event: Event): void => {
    if (!isPresentationOwnerFocused(context.dependencies.owner) || !isAvailableFocusTarget(messagesArea) || !isMainTimelineKeyboardScrollForArea(event, messagesArea)) return;
    const upward = isUpwardScrollKey(event);
    if (!scrollReachesContainer(messagesArea, event.target, upward ? 'up' : 'down')) return;
    if (upward) {
        releaseAutoScrollLockFromUserIntent(context, messagesArea);
    } else {
        markUserScrollIntent(context);
    }
};

const handleScrollbarPointerIntent = (context: ChatUIManagerContext, messagesArea: HTMLElement, event: Event): void => {
    if (event instanceof PointerEvent && isMainTimelineUserScrollIntent(event, messagesArea)) {
        releaseAutoScrollLockFromUserIntent(context, messagesArea);
    }
};

const handleWheelIntent = (context: ChatUIManagerContext, messagesArea: HTMLElement, event: Event): void => {
    if (!isMainTimelineUserScrollIntent(event, messagesArea)) return;
    if (event instanceof WheelEvent && event.deltaY < 0) {
        releaseAutoScrollLockFromUserIntent(context, messagesArea);
        return;
    }
    markUserScrollIntent(context);
};

const disposeAutoScrollIntentListeners = (context: ChatUIManagerContext): void => {
    for (const dispose of context.state.autoScrollIntentDisposers) {
        dispose();
    }
    context.state.autoScrollIntentDisposers = [];
    context.state.autoScrollUserIntentActive = false;
    cancelUserScrollReveal(context);
};

const completeUserScrollReveal = (context: ChatUIManagerContext, generation: number): void => {
    if (generation !== context.state.conversationScrollRestoreGeneration || (!context.state.autoScrollRevealPendingDeparture && pendingNativeReveals.get(context)?.generation !== generation)) return;
    cancelUserScrollReveal(context);
    const messagesArea = context.state.messagesAutoScrollLockArea;
    if (!(messagesArea instanceof HTMLElement) || !messagesArea.isConnected) return;
    syncAutoScrollStateFromScroll(context, messagesArea, isMainTimelineAtBottom(messagesArea), () => {});
    syncInputWrapperScrollState(context);
};

const isUserScrollRevealAligned = (context: ChatUIManagerContext, target: Element, options: ScrollIntoViewOptions): boolean => {
    if (options.behavior === 'instant' || prefersReducedMotion(target)) return true;
    const messagesArea = context.state.messagesAutoScrollLockArea;
    if (messagesArea === null || !messagesArea.contains(target)) return false;
    const area = measureLayoutBox(messagesArea);
    const rectangle = measureLayoutBox(target);
    const areaStyle = getComputedStyleStrict(messagesArea);
    const targetStyle = getComputedStyleStrict(target);
    const top = area.top + messagesArea.clientTop + parsePositiveCssPixelValue(areaStyle.scrollPaddingTop, 0);
    const bottom = area.top + messagesArea.clientTop + messagesArea.clientHeight - parsePositiveCssPixelValue(areaStyle.scrollPaddingBottom, 0);
    const targetTop = rectangle.top - parsePositiveCssPixelValue(targetStyle.scrollMarginTop, 0);
    const targetBottom = rectangle.bottom + parsePositiveCssPixelValue(targetStyle.scrollMarginBottom, 0);
    const block = options.block ?? 'nearest';
    let offset = 0;
    if (block === 'start') offset = targetTop - top;
    else if (block === 'end') offset = targetBottom - bottom;
    else if (block === 'center') offset = (targetTop + targetBottom - top - bottom) / 2;
    else if (!(targetTop >= top && targetBottom <= bottom) && !(targetTop < top && targetBottom > bottom)) {
        const aboveBand = targetTop < top;
        const fitsBand = targetBottom - targetTop <= bottom - top;
        offset = aboveBand === fitsBand ? targetTop - top : targetBottom - bottom;
    }
    return Math.abs(clampNumber(messagesArea.scrollTop + offset, 0, Math.max(0, messagesArea.scrollHeight - messagesArea.clientHeight)) - messagesArea.scrollTop) < 1;
};

const revealNativeUserScroll = (context: ChatUIManagerContext, target: Element, options: ScrollIntoViewOptions): void => {
    const generation = context.state.conversationScrollRestoreGeneration;
    const messagesArea = context.state.messagesAutoScrollLockArea;
    if (messagesArea !== null && messagesArea.contains(target)) {
        const deadlineTimer = context.dependencies.runtime.setTimer(() => completeUserScrollReveal(context, generation), NATIVE_REVEAL_DEADLINE_MS);
        pendingNativeReveals.set(context, { generation, target, options: { ...options }, deadlineTimer, release: beginMainTimelineProgrammaticScroll(messagesArea) });
    }
    try {
        scrollElementIntoView(target, options);
    } catch (error) {
        completeUserScrollReveal(context, generation);
        throw error;
    }
    if (isUserScrollRevealAligned(context, target, options)) completeUserScrollReveal(context, generation);
};

const setupAutoScrollIntentListeners = (context: ChatUIManagerContext, messagesArea: HTMLElement): void => {
    disposeAutoScrollIntentListeners(context);
    const documentRef = context.dependencies.dom.getDocument();
    const touchConstructor = typeof TouchEvent === 'function' ? TouchEvent : null;
    let lastTouchClientY: number | null = null;
    const handleTouchStart = (event: Event): void => {
        if (touchConstructor === null || !(event instanceof touchConstructor) || event.touches.length === 0) {
            lastTouchClientY = null;
        } else {
            const firstTouch = event.touches[0] ?? null;
            lastTouchClientY = firstTouch ? measureViewportTouchPoint(firstTouch).y : null;
        }
        if (isMainTimelineUserScrollIntent(event, messagesArea)) markUserScrollIntent(context);
    };
    const handleTouchMove = (event: Event): void => {
        if (touchConstructor === null || !(event instanceof touchConstructor) || event.touches.length === 0) {
            if (scrollReachesContainer(messagesArea, event.target, null)) markUserScrollIntent(context);
            return;
        }
        const firstTouch = event.touches[0] ?? null;
        const touchClientY = firstTouch ? measureViewportTouchPoint(firstTouch).y : null;
        const previousTouchClientY = lastTouchClientY;
        lastTouchClientY = touchClientY;
        if (previousTouchClientY === null || touchClientY === null || touchClientY === previousTouchClientY) return;
        const upward = touchClientY > previousTouchClientY;
        if (!scrollReachesContainer(messagesArea, event.target, upward ? 'up' : 'down')) return;
        if (upward) {
            releaseAutoScrollLockFromUserIntent(context, messagesArea);
        } else {
            markUserScrollIntent(context);
        }
    };
    context.state.autoScrollIntentDisposers = [
        context.dependencies.runtime.on(messagesArea, 'scrollend', () => {
            const reveal = pendingNativeReveals.get(context);
            const generation = context.state.conversationScrollRestoreGeneration;
            if (userReleaseDepartures.delete(context) || (reveal !== undefined && reveal.generation === generation && isUserScrollRevealAligned(context, reveal.target, reveal.options))) completeUserScrollReveal(context, generation);
        }),
        context.dependencies.runtime.on(messagesArea, 'wheel', (event) => handleWheelIntent(context, messagesArea, event), { passive: true }),
        context.dependencies.runtime.on(messagesArea, 'touchstart', handleTouchStart, { passive: true }),
        context.dependencies.runtime.on(messagesArea, 'touchmove', handleTouchMove, { passive: true }),
        context.dependencies.runtime.on(messagesArea, 'pointerdown', (event) => handleScrollbarPointerIntent(context, messagesArea, event), { passive: true }),
        context.dependencies.runtime.on(documentRef, 'keydown', (event) => handleScrollIntentKey(context, messagesArea, event), { passive: true })
    ];
};

const disposeAutoScrollLockObserver = (context: ChatUIManagerContext): void => {
    context.state.messagesAutoScrollLockDisposer?.();
    context.state.messagesAutoScrollLockDisposer = null;
    context.state.messagesAutoScrollLockArea = null;
};

const disposeAutoScrollLockRuntime = (context: ChatUIManagerContext): void => {
    disposeAutoScrollLockObserver(context);
    disposeAutoScrollIntentListeners(context);
};

const syncAutoScrollLockAttribute = (context: ChatUIManagerContext, messagesArea: HTMLElement | null): void => {
    if (messagesArea instanceof HTMLElement) {
        const value = context.state.activeConversationScrollRestore !== null ? 'restoring' : context.state.autoScrollEnabled ? 'true' : null;
        if (messagesArea.getAttribute(MAIN_TIMELINE_AUTO_SCROLL_LOCK_ATTRIBUTE) !== value) context.dependencies.updateAttribute(messagesArea, MAIN_TIMELINE_AUTO_SCROLL_LOCK_ATTRIBUTE, value);
    }
};

const setupAutoScrollLockRuntime = (context: ChatUIManagerContext, messagesArea: HTMLElement, messagesRoot: HTMLElement, scrollToBottom: (measurement: MainTimelineScrollMeasurement) => void): void => {
    if (context.state.messagesAutoScrollLockDisposer && context.state.messagesAutoScrollLockArea === messagesArea && messagesArea.isConnected) return;
    disposeAutoScrollLockRuntime(context);
    const messagesContainer = context.dependencies.optionalUI(CHAT_SELECTORS.MESSAGES_CONTAINER);
    if (!(messagesContainer instanceof HTMLElement)) throw new Error('Chat messages container is required for auto-scroll lock');
    const coordinator = acquireMainTimelineCoordinator(messagesArea, messagesRoot, context.dependencies.owner);
    let motion: { conversationId: string; lastFrameAt: number; easingMs: number } | null = null;
    let footer: { message: Element | null; restingBottom: number; overflows: boolean } | null = null;
    let footerLag = 0;
    const setFooterGap = (gap: number): void => {
        syncStyleProperty(messagesRoot, '--chat-streaming-footer-follow-gap', gap !== 0 ? `${gap}px` : '');
    };
    const measureFooter = (measurement: MainTimelineScrollMeasurement): { bottom: number; rounding: number } => {
        const overflow = Math.max(0, measurement.scrollHeight - measurement.clientHeight);
        const content = measureLayoutBox(messagesRoot);
        const paddingBottom = parsePositiveCssPixelValue(getComputedStyleStrict(messagesArea).paddingBottom, 0);
        const extent = measurement.scrollTop + content.bottom - measureLayoutBox(messagesArea).top - messagesArea.clientTop + paddingBottom;
        const rounding = overflow > 0 && content.height > 0 ? extent - Math.round(extent) : 0;
        const restingBottom = extent - overflow - rounding;
        footerLag = motion !== null && footer?.message === messagesRoot.lastElementChild ? Math.max(0, footerLag + (footer.overflows ? 0 : restingBottom - footer.restingBottom)) : 0;
        footer = { message: messagesRoot.lastElementChild, restingBottom, overflows: overflow > 0 };
        return { bottom: overflow + rounding, rounding };
    };
    const canFollow = (): boolean => context.state.autoScrollEnabled && context.state.activeConversationScrollRestore === null && messagesArea.isConnected;
    const stopFollow = (): void => {
        motion = null;
        footerLag = 0;
    };
    const measureFollow = (readScroll: () => MainTimelineScrollMeasurement): (() => void) | null => {
        if (!canFollow()) {
            stopFollow();
            return () => setFooterGap(0);
        }
        const measurement = readScroll();
        const { bottom, rounding } = measureFooter(measurement);
        const gap = resolveMainTimelineBottom(measurement) - measurement.scrollTop;
        if (gap === 0 && footerLag === 0 && !context.state.autoScrollUserIntentActive && isMainTimelineAutoScrollLocked(messagesArea)) {
            stopFollow();
            return () => setFooterGap(bottom - measurement.scrollTop);
        }
        const active = motion;
        if (active === null || (gap === 0 && footerLag === 0) || active.conversationId !== context.dependencies.session.getCurrentConversationId() || messagesArea.ownerDocument.visibilityState === 'hidden') {
            stopFollow();
            return () => {
                setFooterGap(rounding);
                if (canFollow()) scrollToBottom(measurement);
            };
        }
        const now = performance.now();
        const elapsed = clampNumber(now - active.lastFrameAt, 1, BOTTOM_FOLLOW_MAX_FRAME_STEP_MS);
        const resolveAdvance = (distance: number): number => (distance <= 2 ? distance : Math.max(1, distance * (1 - Math.exp(-elapsed / active.easingMs))));
        return () => {
            if (!canFollow() || active !== motion) return;
            active.lastFrameAt = now;
            const appliedTop = gap === 0 ? measurement.scrollTop : writeMainTimelineScrollTop(messagesArea, measurement.scrollTop + resolveAdvance(gap), measurement.scrollTop);
            if (gap !== 0 && appliedTop === measurement.scrollTop) {
                stopFollow();
                setFooterGap(rounding);
                return;
            }
            footerLag -= resolveAdvance(footerLag);
            setFooterGap(bottom - appliedTop + footerLag);
            coordinator.scheduleFrame('auto-scroll-lock', measureFollow);
        };
    };
    const requestAnimatedFollow = (): boolean => {
        if (!canFollow() || !isMainTimelineAutoScrollLocked(messagesArea) || messagesArea.ownerDocument.visibilityState === 'hidden') return false;
        const conversationId = context.dependencies.session.getCurrentConversationId();
        if (motion === null || motion.conversationId !== conversationId) {
            if (!conversationId) return false;
            const easingMs = scaleAnimationDurationMs(BOTTOM_FOLLOW_EASING_MS, messagesArea);
            if (easingMs === 0) return false;
            motion = { conversationId, lastFrameAt: performance.now(), easingMs };
        }
        coordinator.scheduleFrame('auto-scroll-lock', measureFollow);
        return true;
    };
    const reconcileLockedPosition = (): void => {
        if (!canFollow()) return;
        if (!requestAnimatedFollow()) {
            measureFollow(() => measureMainTimelineScroll(messagesArea))?.();
            return;
        }
        const measurement = measureMainTimelineScroll(messagesArea);
        const { bottom } = measureFooter(measurement);
        setFooterGap(bottom - measurement.scrollTop + footerLag);
    };
    const reconcileAfterTransition = (event: Event): void => {
        if (event instanceof TransitionEvent && SCROLL_LAYOUT_TRANSITIONS.has(event.propertyName)) reconcileLockedPosition();
    };
    const transitionEndDisposer = context.dependencies.runtime.on(messagesContainer, 'transitionend', reconcileAfterTransition);
    const transitionCancelDisposer = context.dependencies.runtime.on(messagesContainer, 'transitioncancel', reconcileAfterTransition);
    const resizeDisposer = coordinator.subscribeResize(reconcileLockedPosition);
    const messagesAreaResizeDisposer = coordinator.observeResize(messagesArea);
    const messagesResizeDisposer = coordinator.observeResize(messagesContainer);
    const mutationDisposer = coordinator.subscribeMutations((records) => {
        const contentChanged = records.some((record) => record.target !== messagesRoot || record.attributeName !== 'style');
        if (contentChanged && canFollow() && !requestAnimatedFollow()) coordinator.scheduleFrame('auto-scroll-lock', measureFollow);
    });
    animatedBottomFollowers.set(messagesArea, requestAnimatedFollow);
    context.state.messagesAutoScrollLockDisposer = () => {
        animatedBottomFollowers.delete(messagesArea);
        transitionEndDisposer();
        transitionCancelDisposer();
        mutationDisposer();
        messagesResizeDisposer();
        messagesAreaResizeDisposer();
        resizeDisposer();
        coordinator.cancelFrame('auto-scroll-lock');
        setFooterGap(0);
        coordinator.release();
    };
    context.state.messagesAutoScrollLockArea = messagesArea;
    setupAutoScrollIntentListeners(context, messagesArea);
};

const syncAutoScrollStateFromScroll = (context: ChatUIManagerContext, messagesArea: HTMLElement, atBottom: boolean, restoreLockedScrollPosition: () => void): void => {
    if (!atBottom) context.state.autoScrollRevealPendingDeparture = false;
    if (atBottom && !context.state.autoScrollRevealPendingDeparture) {
        context.state.autoScrollEnabled = true;
    } else if (context.state.autoScrollUserIntentActive) {
        context.state.autoScrollEnabled = false;
    } else if (context.state.autoScrollEnabled) {
        restoreLockedScrollPosition();
    }
    context.state.autoScrollUserIntentActive = false;
    syncAutoScrollLockAttribute(context, messagesArea);
};

export { cancelUserScrollReveal, completeUserScrollReveal, revealNativeUserScroll, disposeAutoScrollLockRuntime, requestAnimatedAutoScrollFollow, isMainTimelineUserScrollIntent, markUserScrollIntent, setupAutoScrollLockRuntime, syncAutoScrollLockAttribute, syncAutoScrollStateFromScroll };
