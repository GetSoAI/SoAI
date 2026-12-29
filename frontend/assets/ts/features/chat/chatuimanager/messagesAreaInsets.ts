/* SoAI - Chat message area floating-input inset ownership [frontend/assets/ts/features/chat/chatuimanager/messagesAreaInsets.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { parsePositiveCssPixelValue } from '@core/dom/attributes.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import { requestAnimatedAutoScrollFollow } from '@features/chat/chatuimanager/autoScrollLockRuntime.ts';
import type { ChatUIManagerContext } from '@features/chat/chatuimanager/types.ts';
import { acquireMainTimelineCoordinator } from '@features/chat/mainTimelineCoordinator.ts';
import { resolveMainTimelineBottom, writeMainTimelineScrollOffset } from '@features/chat/mainTimelineScroll.ts';
import { isConversationScrollRestoreActive } from '@features/chat/chatuimanager/conversationScrollRestoration.ts';
import { measureRestingPreviewEdges } from '@features/chat/chatuimanager/previewLayout.ts';

const CSS_VAR_MESSAGES_PADDING_BOTTOM = '--chat-messages-padding-bottom';
const CSS_VAR_MESSAGES_PADDING_TOP = '--chat-messages-padding-top';
const CSS_VAR_FLOATING_INPUT_INSET = '--chat-floating-input-inset';
const CSS_VAR_PLAN_OVERLAY_HEIGHT = '--chat-plan-overlay-height';
const INPUT_WRAPPER_SELECTOR = '.chat-input-wrapper';
const CONVERSATION_HEADER_SELECTOR = '.chat-conversation-header';
const PLAN_OVERLAY_SELECTOR = '.agent-todo-panel-container';
const PLAN_VISIBILITY_ATTRIBUTE = 'data-agent-todo-panel-visibility';
const PREVIEWS_CONTAINER_SELECTOR = '.chat-previews-container';

const readMessagesAreaVisibleInsets = (messagesArea: HTMLElement): { top: number; bottom: number } => {
    const windowRef = messagesArea.ownerDocument.defaultView;
    if (!windowRef) throw new Error('Chat visible insets require an owning window');
    const style = windowRef.getComputedStyle(messagesArea);
    const headerOffset = parsePositiveCssPixelValue(style.getPropertyValue('--chat-conversation-header-offset'), 0);
    const planHeight = parsePositiveCssPixelValue(style.getPropertyValue(CSS_VAR_PLAN_OVERLAY_HEIGHT), 0);
    return { top: headerOffset + planHeight, bottom: parsePositiveCssPixelValue(style.getPropertyValue(CSS_VAR_FLOATING_INPUT_INSET), 0) };
};

export const setupMessagesAreaInsets = (context: ChatUIManagerContext): (() => void) | null => {
    const messagesAreaCandidate = context.dependencies.optionalUI(CHAT_SELECTORS.MESSAGES_AREA);
    if (!(messagesAreaCandidate instanceof HTMLElement)) {
        return null;
    }
    const messagesArea = messagesAreaCandidate;
    const messagesRootCandidate = context.dependencies.optionalUI(CHAT_SELECTORS.MESSAGES);
    if (!(messagesRootCandidate instanceof HTMLElement)) {
        return null;
    }
    const messagesRoot = messagesRootCandidate;
    const transcriptContent = messagesRoot.parentElement;
    if (!(transcriptContent instanceof HTMLElement)) {
        return null;
    }

    const insetSurface = messagesArea.parentElement;
    if (insetSurface === null) {
        return null;
    }

    const inputWrapperCandidate = context.dependencies.optionalUI(INPUT_WRAPPER_SELECTOR);
    if (!(inputWrapperCandidate instanceof HTMLElement)) {
        return null;
    }
    const inputWrapper = inputWrapperCandidate;

    const conversationHeaderCandidate = context.dependencies.optionalUI(CONVERSATION_HEADER_SELECTOR);
    const conversationHeader = conversationHeaderCandidate instanceof HTMLElement ? conversationHeaderCandidate : null;
    const headerContainer = conversationHeader?.closest('.chat-main-container');
    const headerStyleTarget = headerContainer instanceof HTMLElement ? headerContainer : messagesArea;

    const planOverlayCandidate = context.dependencies.optionalUI(PLAN_OVERLAY_SELECTOR);
    const planOverlay = planOverlayCandidate instanceof HTMLElement ? planOverlayCandidate : null;

    const previewsContainerCandidate = context.dependencies.optionalUI(PREVIEWS_CONTAINER_SELECTOR);
    const previewsContainer = previewsContainerCandidate instanceof HTMLElement ? previewsContainerCandidate : null;

    const win = context.dependencies.dom.getDocument().defaultView;
    if (!win) {
        return null;
    }
    if (typeof win.ResizeObserver !== 'function' || typeof win.MutationObserver !== 'function') {
        return null;
    }
    const coordinator = acquireMainTimelineCoordinator(messagesArea, messagesRoot, context.dependencies.owner);

    const baselinePaddingBottomPx = parsePositiveCssPixelValue(win.getComputedStyle(transcriptContent).paddingBottom, 0);
    const messageGapPx = (() => {
        if (!messagesRoot.isConnected) {
            return 0;
        }
        const computed = win.getComputedStyle(messagesRoot);
        return parsePositiveCssPixelValue(computed.rowGap || computed.gap, 0);
    })();

    const clearInsetStyles = (): void => {
        context.dependencies.dom.setStyle(transcriptContent, CSS_VAR_MESSAGES_PADDING_BOTTOM, null);
        context.dependencies.dom.setStyle(messagesArea, CSS_VAR_MESSAGES_PADDING_TOP, null);
        context.dependencies.dom.setStyle(insetSurface, CSS_VAR_FLOATING_INPUT_INSET, null);
        context.dependencies.dom.setStyle(headerStyleTarget, CSS_VAR_PLAN_OVERLAY_HEIGHT, null);
    };

    const insetValues = new Map<string, string | null>();
    const readContentPaddingTop = (): number => parsePositiveCssPixelValue(win.getComputedStyle(transcriptContent).paddingTop, 0) - parsePositiveCssPixelValue(win.getComputedStyle(messagesArea).getPropertyValue('--chat-global-header-overlap'), 0);
    let previousContentPaddingTopPx = readContentPaddingTop();

    const apply = (): void => {
        if (!messagesArea.isConnected || !inputWrapper.isConnected) {
            insetValues.clear();
            clearInsetStyles();
            return;
        }
        let insetChanged = false;
        const setInset = (element: HTMLElement, property: string, value: string | null): void => {
            if (insetValues.get(property) === value) return;
            context.dependencies.dom.setStyle(element, property, value);
            insetValues.set(property, value);
            insetChanged = true;
        };
        const scrollTopBeforeInsets = messagesArea.scrollTop;
        const preserveReadingPosition = !context.state.autoScrollEnabled && scrollTopBeforeInsets > 0;
        const preservesNativeGesture = preserveReadingPosition && coordinator.isNativeGestureActive();
        const contentPaddingTopBeforeInsets = preserveReadingPosition ? readContentPaddingTop() : 0;
        setInset(messagesArea, CSS_VAR_MESSAGES_PADDING_TOP, preservesNativeGesture ? `calc(var(--chat-global-header-overlap) + ${contentPaddingTopBeforeInsets}px)` : null);
        let panelHeightPx = 0;
        if (planOverlay && planOverlay.isConnected) {
            const planRect = measureLayoutBox(planOverlay);
            panelHeightPx = Math.max(0, planRect.height);
        }
        const areaRect = measureLayoutBox(messagesArea);
        const overlayTops: number[] = [];
        const inputRect = measureLayoutBox(inputWrapper);
        overlayTops.push(inputRect.top);
        if (previewsContainer && previewsContainer.isConnected && !previewsContainer.classList.contains('u-hidden')) {
            const previewsRect = measureRestingPreviewEdges(previewsContainer);
            if (previewsRect.height > 0) {
                overlayTops.push(previewsRect.top);
            }
        }
        const overlapPx = areaRect.bottom - Math.min(...overlayTops);
        const clampedOverlapPx = clampNumber(overlapPx, 0, areaRect.height);
        const padded = Math.max(baselinePaddingBottomPx, clampedOverlapPx + messageGapPx);
        setInset(headerStyleTarget, CSS_VAR_PLAN_OVERLAY_HEIGHT, `${Math.round(panelHeightPx)}px`);
        setInset(insetSurface, CSS_VAR_FLOATING_INPUT_INSET, `${Math.round(clampedOverlapPx)}px`);
        setInset(transcriptContent, CSS_VAR_MESSAGES_PADDING_BOTTOM, `${Math.round(padded)}px`);
        const contentPaddingTopPx = readContentPaddingTop();
        const paddingTopDelta = contentPaddingTopPx - previousContentPaddingTopPx;
        previousContentPaddingTopPx = contentPaddingTopPx;
        if ((!insetChanged && paddingTopDelta === 0 && !context.state.autoScrollEnabled) || isConversationScrollRestoreActive(context)) return;
        if (context.state.autoScrollEnabled && requestAnimatedAutoScrollFollow(messagesArea)) return;
        const maximumScrollTop = resolveMainTimelineBottom(messagesArea);
        const readingScrollTop = preserveReadingPosition ? scrollTopBeforeInsets + paddingTopDelta : 0;
        const targetScrollTop = context.state.autoScrollEnabled ? maximumScrollTop : clampNumber(readingScrollTop, 0, maximumScrollTop);
        writeMainTimelineScrollOffset(messagesArea, targetScrollTop - messagesArea.scrollTop, scrollTopBeforeInsets);
    };

    const scheduleApply = (): void => {
        coordinator.scheduleFrame('messages-area-insets', () => () => apply());
    };

    const resizeTargets = new Set<Element>([messagesArea, inputWrapper]);
    if (planOverlay) {
        resizeTargets.add(planOverlay);
    }
    if (previewsContainer) {
        resizeTargets.add(previewsContainer);
    }
    const resizeObservationDisposers = Array.from(resizeTargets, (target) => coordinator.observeResize(target));
    const resizeSubscriptionDisposer = coordinator.subscribeResize((entries) => {
        if (entries.some((entry) => resizeTargets.has(entry.target))) {
            scheduleApply();
        }
    });

    const mutationObserver = new win.MutationObserver(scheduleApply);
    if (planOverlay) {
        mutationObserver.observe(planOverlay, { attributes: true, attributeFilter: ['class', 'style', PLAN_VISIBILITY_ATTRIBUTE], childList: true, subtree: true });
    }

    const windowDisposer = context.dependencies.runtime.on(win, 'resize', () => scheduleApply());
    const scaleDisposer = context.dependencies.runtime.on(win, INTERFACE_SCALE_CHANGED_EVENT, () => scheduleApply());
    const scrollDisposer = context.dependencies.runtime.on(
        messagesArea,
        'scroll',
        () => {
            if (!context.state.autoScrollEnabled) scheduleApply();
        },
        { passive: true }
    );
    const gestureSettledDisposer = coordinator.subscribeNativeGestureSettled(scheduleApply);

    apply();

    return () => {
        windowDisposer();
        scaleDisposer();
        scrollDisposer();
        gestureSettledDisposer();
        mutationObserver.disconnect();
        resizeSubscriptionDisposer();
        for (const disposeResizeObservation of resizeObservationDisposers) {
            disposeResizeObservation();
        }
        coordinator.cancelFrame('messages-area-insets');
        coordinator.release();
        clearInsetStyles();
    };
};

export { readMessagesAreaVisibleInsets };
