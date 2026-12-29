/* SoAI - Chat composer auto-hide chrome surface [frontend/assets/ts/features/chat/chatuimanager/chatComposerChromeSurface.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isKeyboardCompositionEvent } from '@core/dom/keyboardComposition.ts';
import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { isPresentationOwnerFocused } from '@core/presentationOwner.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { isEditableKeyTarget, isMainTimelineAtBottom } from '@features/chat/mainTimelineScroll.ts';
import { createChatChromeSurfaceController, type ChatChromeSurfaceController } from '@features/chat/chatuimanager/chatChromeSurfaceController.ts';
import { COMPOSER_TRANSITION_FOLDED_CLASS } from '@features/chat/chatuimanager/conversationTransition.ts';
import { getComposerInput, getElement, isAnyElementShown } from '@features/chat/chatuimanager/dom.ts';
import type { ChatUIManagerContext, ElementSelectorKey } from '@features/chat/chatuimanager/types.ts';
import { COMPOSER_STOP_MODE_CLASS } from '@features/chat/chatuimanager/view.ts';

const AUTO_HIDDEN_CLASS = 'chat-input-wrapper--auto-hidden';
const FLOATING_STOP_CLASS = 'chat-input-wrapper--floating-stop';
const INPUT_WRAPPER_SELECTOR = '.chat-input-wrapper';
const CHAT_PAGE_SELECTOR = '.chat-container';
const DRAFT_PREVIEW_KEYS: readonly ElementSelectorKey[] = ['preview', 'voiceRecordingPreview'];

const resolveInputWrapper = (context: ChatUIManagerContext): HTMLElement | null => {
    const wrapper = getComposerInput(context)?.closest(INPUT_WRAPPER_SELECTOR);
    return wrapper instanceof HTMLElement ? wrapper : null;
};

const isPrintableKey = (event: KeyboardEvent): boolean => event.key.length === 1 && event.key !== ' ' && !event.metaKey && (!(event.ctrlKey || event.altKey) || event.getModifierState('AltGraph'));

const isPasteShortcut = (event: KeyboardEvent): boolean => (event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === 'v';

const isTypingRevealKey = (event: KeyboardEvent): boolean => !event.defaultPrevented && !isKeyboardCompositionEvent(event) && (isPrintableKey(event) || isPasteShortcut(event));

export const setupChatComposerChromeSurface = (context: ChatUIManagerContext, isGlobalPinned: () => boolean): ChatChromeSurfaceController => {
    const dependencies = context.dependencies;
    const documentRef = dependencies.dom.getDocument();
    let compositionActive = false;
    let stopFloating = false;
    let conversationSelectionActive = false;
    let selectionDragActive = false;

    const isFloatingStop = (target: EventTarget | null): boolean => stopFloating && target instanceof Node && getElement(context, 'actionBtn')?.contains(target) === true;

    const hasDraftActivity = (wrapper: HTMLElement): boolean => {
        const input = getComposerInput(context);
        const hasText = input instanceof HTMLTextAreaElement && input.value !== '';
        const focused = documentRef.activeElement;
        const composerFocused = wrapper.contains(focused) && !isFloatingStop(focused);
        return hasText || compositionActive || composerFocused || isAnyElementShown(context, DRAFT_PREVIEW_KEYS) || dependencies.session.hasPendingAttachmentProcessing();
    };

    const toggleWrapperClass = (wrapper: HTMLElement, className: string, active: boolean): boolean => {
        if (wrapper.classList.contains(className) === active) return false;
        dependencies.toggleClassName(wrapper, className, active);
        return true;
    };

    const controller: ChatChromeSurfaceController = createChatChromeSurfaceController(context, {
        isGlobalPinned,
        config: {
            revealEdge: 'bottom',
            resolveElement: () => resolveInputWrapper(context),
            resolveInteractionElements: (wrapper) => [wrapper],
            resolveRevealBounds: (wrapper) => measureLayoutBox(wrapper),
            isPinned: (wrapper) => !dependencies.settings.isAutoHideChatComposerEnabled() || (!dependencies.messageManager.isMessageEditing() && hasDraftActivity(wrapper)),
            isTemporaryHideExempt: (shown) => {
                const messagesArea = getElement(context, 'messagesArea');
                return messagesArea !== null && dependencies.session.getCurrentConversation()?.history?.hasNewer !== true && isMainTimelineAtBottom(messagesArea) && (!selectionDragActive || shown);
            },
            isRevealBlocked: () => dependencies.messageManager.isMessageEditing(),
            isPointerTargetIgnored: isFloatingStop,
            project: (wrapper, visible) => {
                stopFloating = !visible && (stopFloating || getElement(context, 'actionBtn')?.classList.contains(COMPOSER_STOP_MODE_CLASS) === true);
                const visibilityChanged = toggleWrapperClass(wrapper, AUTO_HIDDEN_CLASS, !visible);
                const stopPositionChanged = toggleWrapperClass(wrapper, FLOATING_STOP_CLASS, stopFloating);
                return visibilityChanged || stopPositionChanged;
            }
        }
    });

    const handleCompositionChange = (active: boolean): void => {
        compositionActive = active;
        controller.commit();
    };

    const isTypingRevealTarget = (target: EventTarget | null, input: HTMLTextAreaElement): boolean => {
        if (target === documentRef.body) return true;
        if (!(target instanceof Element) || isEditableKeyTarget(target)) return false;
        return input.closest(CHAT_PAGE_SELECTOR)?.contains(target) === true || input.closest('.page-pane') === target;
    };

    const handleDocumentKeyDown = (event: Event): void => {
        if (!isPresentationOwnerFocused(dependencies.owner) || !(event instanceof KeyboardEvent) || !isTypingRevealKey(event) || conversationSelectionActive) return;
        const input = getComposerInput(context);
        if (!(input instanceof HTMLTextAreaElement) || !isTypingRevealTarget(event.target, input) || !isAvailableFocusTarget(input) || dependencies.messageManager.isMessageEditing()) return;
        const foldedComposer = input.closest(`.${COMPOSER_TRANSITION_FOLDED_CLASS}`);
        if (controller.isShown() && foldedComposer === null) return;
        foldedComposer?.classList.remove(COMPOSER_TRANSITION_FOLDED_CLASS);
        controller.reset();
        input.focus({ preventScroll: true });
    };

    const handleSelectionChange = (): void => {
        const selection = documentRef.getSelection();
        const messagesArea = getElement(context, 'messagesArea');
        conversationSelectionActive = false;
        if (selection !== null && !selection.isCollapsed && messagesArea !== null) {
            for (let rangeIndex = 0; rangeIndex < selection.rangeCount; rangeIndex += 1) {
                if (selection.getRangeAt(rangeIndex).intersectsNode(messagesArea)) {
                    conversationSelectionActive = true;
                    break;
                }
            }
        }
        controller.setTemporarilyHidden(conversationSelectionActive);
    };

    const handleSelectionPointer = (event: Event): void => {
        if (!(event instanceof PointerEvent) || event.pointerType !== 'mouse') return;
        if (event.type === 'pointerdown') {
            const messagesArea = getElement(context, 'messagesArea');
            selectionDragActive = event.button === 0 && event.target instanceof Node && messagesArea?.contains(event.target) === true;
        } else if (selectionDragActive && (event.buttons === 0 || event.type === 'pointercancel')) {
            selectionDragActive = false;
            controller.commit();
        }
    };

    const wrapper = resolveInputWrapper(context);
    const input = getComposerInput(context);
    if (wrapper !== null && input !== null) {
        for (const eventType of ['pointerdown', 'pointerup', 'pointercancel', 'pointermove']) {
            controller.addDisposer(dependencies.runtime.on(documentRef, eventType, handleSelectionPointer, { passive: true }));
        }
        controller.addDisposer(dependencies.runtime.on(documentRef, 'selectionchange', handleSelectionChange));
        controller.addDisposer(dependencies.runtime.on(documentRef, 'keydown', handleDocumentKeyDown));
        controller.addDisposer(dependencies.runtime.on(wrapper, 'focusin', () => controller.commit(), { passive: true }));
        controller.addDisposer(dependencies.runtime.on(wrapper, 'compositionstart', () => handleCompositionChange(true), { passive: true }));
        controller.addDisposer(dependencies.runtime.on(wrapper, 'compositionend', () => handleCompositionChange(false), { passive: true }));
        handleSelectionChange();
    }

    return controller;
};
