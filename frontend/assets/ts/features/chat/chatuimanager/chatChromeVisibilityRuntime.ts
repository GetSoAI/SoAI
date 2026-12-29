/* SoAI - Chat chrome auto-hide presentation runtime [frontend/assets/ts/features/chat/chatuimanager/chatChromeVisibilityRuntime.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureViewportPoint } from '@core/layout/elementGeometry.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';

import { CSS_CLASSES } from '@core/cssConstants.ts';
import { setupChatComposerChromeSurface } from '@features/chat/chatuimanager/chatComposerChromeSurface.ts';
import { setupChatConversationHeaderChromeSurface } from '@features/chat/chatuimanager/chatConversationHeaderChromeSurface.ts';
import { isConversationScrollRestoreActive } from '@features/chat/chatuimanager/conversationScrollRestoration.ts';
import { getElement, isAnyElementShown } from '@features/chat/chatuimanager/dom.ts';
import { syncInputWrapperScrollState } from '@features/chat/chatuimanager/scrollState.ts';
import type { ChatChromeVisibilityRuntime, ChatUIManagerContext, ElementSelectorKey } from '@features/chat/chatuimanager/types.ts';
import { isMainTimelineScrollInProgress } from '@features/chat/mainTimelineCoordinator.ts';
import { consumeMainTimelineProgrammaticScrollOffset, isMainTimelineProgrammaticScrollActive, measureMainTimelineScroll, type MainTimelineScrollMeasurement } from '@features/chat/mainTimelineScroll.ts';

const AVATAR_POINTER_HOVER = 'data-avatar-pointer-hover';
const ATTENTION_PREVIEW_KEYS: readonly ElementSelectorKey[] = ['toolApprovalPreview', 'askUserPreview', 'secretPromptPreview'];

const isAdvancedScrollPreviewEngaged = (context: ChatUIManagerContext, target: EventTarget | null): boolean => {
    const overlay = context.state.advancedScrollPreviewOverlay;
    if (overlay === null) return false;
    return overlay.classList.contains(CSS_CLASSES.HOVER) || (target instanceof Node && overlay.contains(target));
};

export const setupChatChromeVisibilityRuntime = (context: ChatUIManagerContext): ChatChromeVisibilityRuntime => {
    const dependencies = context.dependencies;
    const documentRef = dependencies.dom.getDocument();
    let lastScrollTop: number | null = null;
    let lastScrollWasProgrammatic = false;
    let lastMousePointerPoint: { x: number; y: number } | null = null;
    let hoveredAvatar: HTMLButtonElement | null = null;
    let pointerAvatar: HTMLButtonElement | null = null;

    const setHoveredAvatar = (avatar: HTMLButtonElement | null): void => {
        if (avatar === hoveredAvatar) return;
        if (hoveredAvatar !== null) syncAttributeValue(hoveredAvatar, AVATAR_POINTER_HOVER, null);
        hoveredAvatar = avatar;
        if (hoveredAvatar !== null) syncAttributeValue(hoveredAvatar, AVATAR_POINTER_HOVER, '');
    };

    const clearAvatarHover = (): void => {
        pointerAvatar = null;
        setHoveredAvatar(null);
    };

    const isGlobalPinned = (): boolean => context.state.activeConversationTransitionId !== null || isAnyElementShown(context, ATTENTION_PREVIEW_KEYS);

    const composer = setupChatComposerChromeSurface(context, isGlobalPinned);
    const surfaces = [setupChatConversationHeaderChromeSurface(context, isGlobalPinned), composer];

    const resolveHideableDistance = ({ scrollHeight, scrollTop, clientHeight }: MainTimelineScrollMeasurement): number => {
        if (dependencies.session.getCurrentConversation()?.history?.hasNewer === true) return Number.POSITIVE_INFINITY;
        return scrollHeight - scrollTop - clientHeight * 2;
    };

    const observeScroll = (): MainTimelineScrollMeasurement | null => {
        if (hoveredAvatar !== null && !hoveredAvatar.matches(':hover')) setHoveredAvatar(null);
        const messagesArea = getElement(context, 'messagesArea');
        if (messagesArea === null) return null;
        const programmaticOffset = consumeMainTimelineProgrammaticScrollOffset(messagesArea);
        lastScrollWasProgrammatic = isMainTimelineProgrammaticScrollActive(messagesArea);
        const measurement = measureMainTimelineScroll(messagesArea);
        if (lastScrollWasProgrammatic) {
            lastScrollTop = measurement.scrollTop;
            return measurement;
        }
        const delta = lastScrollTop === null || isConversationScrollRestoreActive(context) ? 0 : measurement.scrollTop - lastScrollTop - programmaticOffset;
        lastScrollTop = measurement.scrollTop;
        const hideableDistance = resolveHideableDistance(measurement);
        let layoutChanged = false;
        for (const surface of surfaces) {
            if (surface.observeDelta(delta, hideableDistance)) layoutChanged = true;
        }
        return layoutChanged ? null : measurement;
    };

    const sync = (): void => {
        syncInputWrapperScrollState(context);
        const messagesArea = getElement(context, 'messagesArea');
        let hideableDistance: number | null = null;
        const measureHideableDistance = (): number | null => {
            if (messagesArea === null || lastScrollWasProgrammatic || isMainTimelineProgrammaticScrollActive(messagesArea)) return null;
            hideableDistance ??= resolveHideableDistance(measureMainTimelineScroll(messagesArea));
            return hideableDistance;
        };
        for (const surface of surfaces) surface.sync(measureHideableDistance);
    };

    const disposePointerMove = dependencies.runtime.on(
        documentRef,
        'pointermove',
        (event) => {
            if (!(event instanceof PointerEvent) || event.pointerType !== 'mouse') return;
            const point = measureViewportPoint(event);
            const pointerMoved = lastMousePointerPoint === null || point.x !== lastMousePointerPoint.x || point.y !== lastMousePointerPoint.y;
            lastMousePointerPoint = point;
            if (pointerMoved && event.target instanceof Element) {
                const candidate = event.target.closest('.message-avatar-icon--uploadable');
                const avatar = candidate instanceof HTMLButtonElement ? candidate : null;
                if (avatar !== pointerAvatar) {
                    pointerAvatar = avatar;
                    const messagesArea = avatar === null ? null : getElement(context, 'messagesArea');
                    setHoveredAvatar(avatar !== null && messagesArea !== null && messagesArea.contains(avatar) && !isMainTimelineScrollInProgress(messagesArea) ? avatar : null);
                }
            }
            const allowReveal = pointerMoved && !isAdvancedScrollPreviewEngaged(context, event.target);
            for (const surface of surfaces) surface.handlePointerMove(event, allowReveal);
        },
        { passive: true }
    );
    const disposePointerLeave = dependencies.runtime.on(documentRef, 'pointerleave', (event) => {
        if (!(event instanceof PointerEvent) || event.pointerType !== 'mouse') return;
        lastMousePointerPoint = null;
        clearAvatarHover();
    });

    sync();

    return {
        observeScroll,
        sync,
        revealComposer: () => composer.reset(),
        reset: () => {
            clearAvatarHover();
            lastScrollTop = null;
            lastScrollWasProgrammatic = false;
            for (const surface of surfaces) surface.reset();
        },
        dispose: () => {
            clearAvatarHover();
            disposePointerMove();
            disposePointerLeave();
            for (const surface of surfaces) surface.dispose();
        }
    };
};
