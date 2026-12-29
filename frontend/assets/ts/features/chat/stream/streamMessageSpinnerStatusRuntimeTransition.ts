/* SoAI - Chat feature stream message spinner status runtime transition [frontend/assets/ts/features/chat/stream/streamMessageSpinnerStatusRuntimeTransition.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { syncAttributeValue, syncTextContent } from '@core/dom/patching.ts';
import { differsBeyondNumbers, SHIMMER_TEXT_ENTER_ANIMATION } from '@core/ui/media/shimmerText.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { type SpinnerStatusState, clearStateTimers, getRuntimeStateByMessageId, removeRuntimeStateByMessageId } from '@features/chat/stream/streamMessageSpinnerStatusState.ts';
import { hasActiveMessageActionButton, resolveActionButtonsLeftElement } from '@features/chat/stream/streamMessageSpinnerStatusDomPolicy.ts';

export const FADING_CLASS = 'message-streaming-status-label-text-fading';
export const VISIBILITY_FADING_CLASS = 'message-streaming-status-visibility-fading';
export const FADE_DURATION_MS = 160;

const MAX_STATUS_TEXT_LENGTH = 1000;
const STATUS_TEXT_CONTINUATION_SUFFIX = '...';
const TEXT_BODY_PREVIOUS_VALUE_ATTRIBUTE = 'data-stream-spinner-previous-text-value';
const TEXT_BODY_CONTENT_ATTRIBUTE = 'data-stream-spinner-text-body-content';
const TEXT_BODY_CONTENT_CLASS_NAME = 'message-streaming-status-label-text-body';

const normalizeSpinnerStatusText = (value: string): string => {
    const trimmed = value.trim();
    if (trimmed.length > MAX_STATUS_TEXT_LENGTH) {
        return trimmed.slice(0, MAX_STATUS_TEXT_LENGTH).trimEnd();
    }
    return trimmed;
};

const applyTooltipAttributes = (element: HTMLElement, text: string): void => {
    const value = text.trim();
    if (!value) {
        setTooltipText(element, '');
        syncAttributeValue(element, 'aria-label', null);
        return;
    }
    setTooltipText(element, value);
    syncAttributeValue(element, 'aria-label', value);
};

const clearSpinnerStatusRuntimeText = (statusElement: HTMLElement, labelElement: HTMLElement, textElement: HTMLElement, actionsElement: HTMLElement): boolean => {
    const hadTextContent = textElement.textContent !== '';
    const hadTextValue = textElement.getAttribute('data-stream-spinner-text-value') !== '';
    const hadPreviousTextValue = textElement.hasAttribute(TEXT_BODY_PREVIOUS_VALUE_ATTRIBUTE);
    textElement.textContent = '';
    textElement.setAttribute('data-stream-spinner-text-value', '');
    clearStatusTextTransitionElement(textElement);
    applyTooltipAttributes(labelElement, '');
    applyTooltipAttributes(statusElement, '');
    applyTooltipAttributes(actionsElement, '');
    return hadTextContent || hadTextValue || hadPreviousTextValue;
};

const resolveTextBodyContentElement = (textElement: HTMLElement): HTMLElement => {
    for (const child of Array.from(textElement.children)) {
        if (child instanceof HTMLElement && child.getAttribute(TEXT_BODY_CONTENT_ATTRIBUTE) === 'true') {
            return child;
        }
    }
    const child = textElement.ownerDocument.createElement('span');
    child.className = TEXT_BODY_CONTENT_CLASS_NAME;
    child.setAttribute(TEXT_BODY_CONTENT_ATTRIBUTE, 'true');
    textElement.appendChild(child);
    return child;
};

const resolveTooltipText = (state: SpinnerStatusState, text: string): string => {
    return state.actionsElement && hasActiveMessageActionButton(state.actionsElement) ? normalizeSpinnerStatusText(text) : '';
};

const renderVisibleSpinnerStatusText = (normalizedText: string): string => {
    if (!normalizedText) {
        return '';
    }
    return normalizedText.endsWith(STATUS_TEXT_CONTINUATION_SUFFIX) ? normalizedText : `${normalizedText}${STATUS_TEXT_CONTINUATION_SUFFIX}`;
};

const clearStatusTextTransitionElement = (textElement: HTMLElement): void => {
    if (!textElement.hasAttribute(TEXT_BODY_PREVIOUS_VALUE_ATTRIBUTE)) return;
    textElement.removeAttribute(TEXT_BODY_PREVIOUS_VALUE_ATTRIBUTE);
    textElement.style.removeProperty('--status-outgoing-width');
    textElement.style.removeProperty('--status-outgoing-opacity');
};

const finishStatusTextTransitionElement = (textElement: HTMLElement): void => {
    if (textElement.classList.contains(FADING_CLASS)) {
        textElement.classList.remove(FADING_CLASS);
    }
    clearStatusTextTransitionElement(textElement);
};

const syncStatusTooltipAttributes = (state: SpinnerStatusState): void => {
    const tooltipText = resolveTooltipText(state, state.lastShownText);
    if (state.labelElement) {
        applyTooltipAttributes(state.labelElement, tooltipText);
    }
    if (state.statusElement) {
        applyTooltipAttributes(state.statusElement, tooltipText);
    }
    if (state.actionsElement) {
        applyTooltipAttributes(state.actionsElement, tooltipText);
    }
};

const applyStatusText = (state: SpinnerStatusState, text: string, continuation = true): void => {
    const normalizedText = normalizeSpinnerStatusText(text);
    const visibleText = continuation ? renderVisibleSpinnerStatusText(normalizedText) : normalizedText;
    if (state.textElement) {
        const element = state.textElement;
        const body = resolveTextBodyContentElement(element);
        const previous = body.textContent ?? '';
        if (previous && previous !== visibleText && visibleText && differsBeyondNumbers(previous, visibleText) && element.isConnected && state.actionsElement?.getAttribute('data-stream-spinner-visible') === 'true' && !isReducedAnimationScope(element)) {
            const width = getComputedStyleStrict(body).width;
            if (element.hasAttribute(TEXT_BODY_PREVIOUS_VALUE_ATTRIBUTE)) {
                const opacity = Number(getComputedStyleStrict(body).opacity);
                if (opacity > 0) {
                    clearStatusTextTransitionElement(element);
                    void body.offsetWidth;
                    element.style.setProperty('--status-outgoing-opacity', String(opacity));
                }
            }
            if (!element.hasAttribute(TEXT_BODY_PREVIOUS_VALUE_ATTRIBUTE)) {
                element.style.setProperty('--status-outgoing-width', width);
                element.setAttribute(TEXT_BODY_PREVIOUS_VALUE_ATTRIBUTE, previous);
                const findIncoming = (): Animation | undefined => body.getAnimations?.().find((animation) => animation instanceof CSSAnimation && animation.animationName === SHIMMER_TEXT_ENTER_ANIMATION);
                const incoming = findIncoming();
                if (incoming) {
                    const finish = (): void => {
                        const current = findIncoming();
                        if (!current || current === incoming) clearStatusTextTransitionElement(element);
                    };
                    incoming.addEventListener('finish', finish, { once: true });
                    incoming.addEventListener('cancel', finish, { once: true });
                } else clearStatusTextTransitionElement(element);
            }
        }
        syncTextContent(body, visibleText);
        syncAttributeValue(state.textElement, 'data-stream-spinner-text-value', visibleText);
    }
    state.lastShownText = normalizedText;
    syncStatusTooltipAttributes(state);
};

const finalizeState = (documentRef: Document, state: SpinnerStatusState): void => {
    clearStateTimers(state);
    state.pendingSettledActions = null;
    if (getRuntimeStateByMessageId(documentRef, state.messageId) === state) {
        removeRuntimeStateByMessageId(documentRef, state.messageId);
    }
    if (state.terminalTransitionActive && state.actionsElement !== null) {
        stopPresenceAnimation(resolveActionButtonsLeftElement(state.actionsElement));
    }
    state.spinnerElement?.classList.remove(FADING_CLASS);
    if (state.textElement) {
        finishStatusTextTransitionElement(state.textElement);
        state.textElement.classList.remove(VISIBILITY_FADING_CLASS);
    }
};

export { applyStatusText, applyTooltipAttributes, clearSpinnerStatusRuntimeText, finalizeState, finishStatusTextTransitionElement, normalizeSpinnerStatusText, syncStatusTooltipAttributes };
