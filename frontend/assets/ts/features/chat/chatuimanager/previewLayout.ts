/* SoAI - Chat preview container layout ownership [frontend/assets/ts/features/chat/chatuimanager/previewLayout.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parsePositiveCssPixelValue } from '@core/dom/attributes.ts';
import { syncStyleProperty } from '@core/dom/patching.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { isRtl } from '@core/layout/direction.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { CHAT_SELECTORS } from '@features/chat/chatConstants.ts';
import { getElement, getComposerInput } from '@features/chat/chatuimanager/dom.ts';
import type { ChatUIManagerContext } from '@features/chat/chatuimanager/types.ts';
import { acquireMainTimelineCoordinator } from '@features/chat/mainTimelineCoordinator.ts';

const CHAT_PREVIEWS_CONTAINER_BOTTOM_VAR = '--chat-previews-container-bottom';
const CHAT_PREVIEWS_CONTAINER_INLINE_START_VAR = '--chat-previews-container-inline-start';
const CHAT_PREVIEWS_CONTAINER_FOCUS_INLINE_START_VAR = '--chat-previews-container-focus-inline-start';
const CHAT_PREVIEWS_CONTAINER_INLINE_END_VAR = '--chat-previews-container-inline-end';
const CHAT_MAIN_CONTAINER_SELECTOR = '.chat-main-container';
const CHAT_INPUT_ACTIONS_SELECTOR = '.chat-input-actions';
const AGENT_MODE_POPUP_SELECTOR = '.agent-mode-popup';

export const measureRestingPreviewEdges = (container: HTMLElement): { top: number; bottom: number; height: number } => {
    const { top, bottom, height } = measureLayoutBox(container);
    const [, verticalTranslation] = getComputedStyleStrict(container).getPropertyValue('translate').split(' ');
    const offset = parsePositiveCssPixelValue(verticalTranslation ?? null, 0);
    return { top: top - offset, bottom: bottom - offset, height };
};

function applyPreviewsContainerInsets(containerElement: HTMLElement, mainContainer: HTMLElement, inputWrapper: HTMLElement, chatInput: HTMLTextAreaElement, popupWidth: number, extraInlineStartPadding: number): void {
    const mainContainerRect = measureLayoutBox(mainContainer);
    const wrapperRect = measureLayoutBox(inputWrapper);
    const inputRect = measureLayoutBox(chatInput);

    const rawBottomInset = mainContainerRect.bottom - wrapperRect.top;
    const rtl = isRtl(mainContainer);
    const rawInlineStartInset = rtl ? mainContainerRect.right - inputRect.right : inputRect.left - mainContainerRect.left;
    const rawInlineEndInset = rtl ? inputRect.left - mainContainerRect.left : mainContainerRect.right - inputRect.right;

    const bottomInset = Math.max(0, rawBottomInset);
    const clampedPopupWidth = clampNumber(popupWidth, 0, inputRect.width);
    const clampedExtraPadding = clampNumber(extraInlineStartPadding, 0, inputRect.width);
    const inlineStartInset = Math.max(0, rawInlineStartInset);
    const focusedInlineStartInset = Math.max(0, rawInlineStartInset + clampedPopupWidth + clampedExtraPadding);
    const inlineEndInset = Math.max(0, rawInlineEndInset);

    syncStyleProperty(containerElement, CHAT_PREVIEWS_CONTAINER_BOTTOM_VAR, `calc(${bottomInset}px + var(--chat-previews-container-gap))`);
    syncStyleProperty(containerElement, CHAT_PREVIEWS_CONTAINER_INLINE_START_VAR, `${inlineStartInset}px`);
    syncStyleProperty(containerElement, CHAT_PREVIEWS_CONTAINER_FOCUS_INLINE_START_VAR, `${focusedInlineStartInset}px`);
    syncStyleProperty(containerElement, CHAT_PREVIEWS_CONTAINER_INLINE_END_VAR, `${inlineEndInset}px`);
}

function clearPreviewsContainerInsets(containerElement: HTMLElement): void {
    syncStyleProperty(containerElement, CHAT_PREVIEWS_CONTAINER_BOTTOM_VAR, '');
    syncStyleProperty(containerElement, CHAT_PREVIEWS_CONTAINER_INLINE_START_VAR, '');
    syncStyleProperty(containerElement, CHAT_PREVIEWS_CONTAINER_FOCUS_INLINE_START_VAR, '');
    syncStyleProperty(containerElement, CHAT_PREVIEWS_CONTAINER_INLINE_END_VAR, '');
}

export function setupPreviewsContainerLayout(context: ChatUIManagerContext, refreshDraftPreview: () => void): void {
    if (context.state.attachedFilesPreviewLayoutDisposer) {
        return;
    }

    const previewsContainer = context.dependencies.optionalUI('.chat-previews-container');
    if (!(previewsContainer instanceof HTMLElement)) {
        return;
    }

    const inputElement = getElement(context, 'input');
    if (!(inputElement instanceof HTMLTextAreaElement)) {
        return;
    }

    const mainContainer = previewsContainer.closest(CHAT_MAIN_CONTAINER_SELECTOR);
    if (!(mainContainer instanceof HTMLElement)) {
        return;
    }

    const wrapper = inputElement.parentElement;
    if (!(wrapper instanceof HTMLElement)) {
        return;
    }

    const actionsElement = context.dependencies.optionalUI(CHAT_INPUT_ACTIONS_SELECTOR, wrapper);
    const actions = actionsElement instanceof HTMLElement ? actionsElement : null;
    const messagesAreaElement = context.dependencies.optionalUI(CHAT_SELECTORS.MESSAGES_AREA);
    const messagesRootElement = context.dependencies.optionalUI(CHAT_SELECTORS.MESSAGES);
    if (!(messagesAreaElement instanceof HTMLElement) || !(messagesRootElement instanceof HTMLElement)) {
        return;
    }
    const win = context.dependencies.dom.getDocument().defaultView;
    if (!win || typeof win.ResizeObserver !== 'function' || typeof win.MutationObserver !== 'function') {
        return;
    }
    const coordinator = acquireMainTimelineCoordinator(messagesAreaElement, messagesRootElement, context.dependencies.owner);

    let popupResizeDisposer: (() => void) | null = null;
    let observedPopup: HTMLElement | null = null;
    const resolvePopupWidth = (): number => {
        const popupElement = context.dependencies.optionalUI(AGENT_MODE_POPUP_SELECTOR, wrapper);
        if (!(popupElement instanceof HTMLElement)) {
            return 0;
        }
        return measureLayoutBox(popupElement).width;
    };

    const update = (): void => {
        if (!previewsContainer.isConnected || !inputElement.isConnected || !mainContainer.isConnected) {
            clearPreviewsContainerInsets(previewsContainer);
            return;
        }

        const activeInput = getComposerInput(context);
        if (!(activeInput instanceof HTMLTextAreaElement)) return;
        const inputRect = measureLayoutBox(activeInput);
        const previewsRect = measureRestingPreviewEdges(previewsContainer);
        const verticalGap = inputRect.top - previewsRect.bottom;
        const extraInlineStartPadding = verticalGap > 0 ? verticalGap : 0;

        applyPreviewsContainerInsets(previewsContainer, mainContainer, wrapper, activeInput, resolvePopupWidth(), extraInlineStartPadding);
        refreshDraftPreview();
    };

    const scheduleUpdate = (): void => {
        coordinator.scheduleFrame('previews-container-layout', () => () => update());
    };

    const attachPopupObserver = (): void => {
        const popupElement = context.dependencies.optionalUI(AGENT_MODE_POPUP_SELECTOR, wrapper);
        if (!(popupElement instanceof HTMLElement)) {
            if (popupResizeDisposer) {
                popupResizeDisposer();
                popupResizeDisposer = null;
                observedPopup = null;
            }
            return;
        }

        if (observedPopup === popupElement) {
            return;
        }

        popupResizeDisposer?.();
        popupResizeDisposer = coordinator.observeResize(popupElement);
        observedPopup = popupElement;
    };

    const resizeTargets = new Set<Element>([mainContainer, previewsContainer, wrapper, inputElement]);
    if (actions) {
        resizeTargets.add(actions);
    }
    const resizeObservationDisposers = Array.from(resizeTargets, (target) => coordinator.observeResize(target));
    const resizeSubscriptionDisposer = coordinator.subscribeResize((entries) => {
        if (entries.some((entry) => resizeTargets.has(entry.target) || entry.target === observedPopup)) {
            scheduleUpdate();
        }
    });

    const mutationObserver = new win.MutationObserver(() => {
        attachPopupObserver();
        scheduleUpdate();
    });
    mutationObserver.observe(wrapper, { childList: true });
    mutationObserver.observe(previewsContainer, { attributes: true, attributeFilter: ['class'] });

    attachPopupObserver();
    update();

    const windowDisposer = context.dependencies.runtime.on(win, 'resize', () => scheduleUpdate());
    const scaleDisposer = context.dependencies.runtime.on(win, INTERFACE_SCALE_CHANGED_EVENT, () => scheduleUpdate());

    context.state.attachedFilesPreviewLayoutDisposer = () => {
        windowDisposer();
        scaleDisposer();
        mutationObserver.disconnect();
        resizeSubscriptionDisposer();
        for (const disposeResizeObservation of resizeObservationDisposers) {
            disposeResizeObservation();
        }
        popupResizeDisposer?.();
        popupResizeDisposer = null;
        observedPopup = null;
        coordinator.cancelFrame('previews-container-layout');
        coordinator.release();
        clearPreviewsContainerInsets(previewsContainer);
    };
}
