/* SoAI - Shared modals modal actions [frontend/assets/ts/core/modals/modalhost/modalActions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setBackDismissal } from '@core/backDismissal.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { acquireModalOwnership, releaseModalOwnership, requireModalOwnership } from '@core/modals/modalhost/ownership.ts';
import { measureElementBorderBoxDimensions } from '@core/layout/elementGeometry.ts';
import { isPresenceExiting } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { applyBehaviorAttributes, prepareModalLayoutState, resolveExitingModalAnimations, setModalOpenState } from '@core/modals/render.ts';
import { applyPosition, enforceBoundaries } from '@core/modals/modalhost/effects.ts';
import { syncFullscreenButton, toggleFullscreen } from '@core/modals/modalhost/eventsFullscreen.ts';
import { advanceModalLayoutGeneration, isModalLayoutCurrent } from '@core/modals/modalhost/layoutGeneration.ts';
import { resolveCenteredPosition, sanitizeSavedModalState } from '@core/modals/modalhost/layoutPolicy.ts';
import { applySizeConstraints, lockModalContentHeight, resetSizeStyles } from '@core/modals/modalhost/sizePolicy.ts';
import { ensureResizeHandles } from '@core/modals/modalhost/layout.ts';
import { dismissTopModal } from '@core/modals/modalhost/eventsPointer.ts';
import { notifyModalClosed, notifyModalOpened } from '@core/modals/modalhost/pageLock.ts';
import type { ModalHostState } from '@core/modals/modalhost/contracts.ts';
import { normalizeModalId } from '@core/modals/guards.ts';
import type { ModalBeforeCloseDetail, ModalOwnership, ModalHandle, ModalCloseOptions, ModalOpenOptions, ModalRegisterOptions, ModalUserCloseReason } from '@core/modals/types.ts';
import { isFunction } from '@core/typeGuards.ts';
import { focusModalElement, rememberFocus, restoreModalFocus, synchronizeModalStackAccessibility } from '@core/modals/modalhost/focusIsolation.ts';

const isOpen = (state: ModalHostState, id: string): boolean => {
    return state.activeStack.includes(id);
};

const raiseModalRoot = (modal: Element): void => {
    if (!(modal instanceof HTMLElement)) {
        return;
    }
    const parent = modal.parentElement;
    if (!(parent instanceof HTMLElement)) return;
    const exitingModal = Array.from(parent.children).find((sibling) => sibling !== modal && sibling.hasAttribute('data-soai-modal-root') && isPresenceExiting(sibling)) ?? null;
    if (modal.nextElementSibling !== exitingModal) parent.insertBefore(modal, exitingModal);
};

const requireModalContent = (modal: Element): HTMLElement => {
    const contentElement = dom.resolve('.modal-content', modal);
    if (!(contentElement instanceof HTMLElement)) {
        throw new Error('Modal content is required for modal layout');
    }
    return contentElement;
};

const isUserInitiatedCloseReason = (reason: string | undefined): reason is ModalUserCloseReason => {
    return reason === 'escape' || reason === 'overlay' || reason === 'trigger';
};

const registerModal = (state: ModalHostState, id: string, options: ModalRegisterOptions): ModalHandle => {
    const modalId = normalizeModalId(id);
    const config = state.registry.register(modalId, options);

    const modal = state.resolveModalElement(modalId);
    if (modal) applyBehaviorAttributes(modal, config);

    return {
        open: (openOptions: ModalOpenOptions) => openModal(state, modalId, openOptions),
        close: (closeOptions?: ModalCloseOptions) => closeModal(state, modalId, closeOptions),
        toggle: (openOptions: ModalOpenOptions, force?: boolean | null) => toggleModal(state, modalId, openOptions, force),
        isOpen: () => isOpen(state, modalId)
    };
};

const resumePausedAnimation = (animation: Animation): void => {
    if (animation.playState === 'paused') animation.play();
};

const openModal = (state: ModalHostState, id: string, options: ModalOpenOptions, reserved?: ModalOwnership): boolean => {
    const modalId = normalizeModalId(id);
    const wasOpen = isOpen(state, modalId);
    const previousOwnership = state.ownership.get(modalId);
    if (previousOwnership && (previousOwnership.owner !== options.owner || (!wasOpen && reserved !== previousOwnership))) throw new Error('Modal is already owned by another presentation');
    const ownership = reserved ?? previousOwnership ?? acquireModalOwnership(state, modalId, options.owner);
    requireModalOwnership(state, ownership);
    let modal: HTMLElement;
    try {
        modal = state.ensureModalElement(modalId);
        requireModalOwnership(state, ownership);
    } catch (error) {
        releaseModalOwnership(state, ownership);
        throw error;
    }

    const config = state.registry.getConfig(modalId);
    applyBehaviorAttributes(modal, config, options.layoutOverride);
    if (options.layoutOverride) {
        state.layoutOverrides.set(modalId, options.layoutOverride);
    } else {
        state.layoutOverrides.delete(modalId);
    }
    raiseModalRoot(modal);
    const bindBack = (): void => {
        setBackDismissal(modal, () => {
            dismissTopModal(state, (id, closeOptions) => closeModal(state, id, closeOptions));
        });
    };
    if (modal instanceof HTMLElement) {
        syncFullscreenButton(state, modalId, modal);
    }

    if (wasOpen) {
        state.activeStack = state.activeStack.filter((value) => value !== modalId);
        state.activeStack.push(modalId);
        setBackDismissal(modal, null);
        bindBack();
        synchronizeModalStackAccessibility(state);
        if (options.force !== true) {
            setModalOpenState(modal, true);
            return true;
        }
    }

    const layoutGeneration = advanceModalLayoutGeneration(state, modalId);
    const content = requireModalContent(modal);
    prepareModalLayoutState(modal);

    try {
        if (!wasOpen) state.bindSession?.(modal, ownership.owner, ownership.signal);
        if (config.presentation === 'window' && !isPresenceExiting(modal)) {
            const savedState = sanitizeSavedModalState(state.storage.getModalState(modalId));
            let sizeResult = applySizeConstraints({
                content,
                config,
                isMobileViewport: state.isMobileViewportState,
                savedState,
                layoutOverride: options.layoutOverride,
                desktopOpenHeight: state.desktopOpenHeights.get(modalId)
            });
            if (sizeResult && !state.isMobileViewportState) {
                const locked = lockModalContentHeight(content, sizeResult);
                state.desktopOpenHeights.set(modalId, locked.desktopOpenHeight);
                sizeResult = locked.sizeResult;
            }
            const sizeOverride = sizeResult ? { width: sizeResult.width, height: sizeResult.height } : null;
            const centeredPosition = resolveCenteredPosition({
                content,
                sizeOverride
            });
            applyPosition(content, centeredPosition);

            if (config.resizable) {
                dom.addClass(content, 'resizable');
                ensureResizeHandles(content);
            } else {
                dom.removeClass(content, 'resizable');
            }

            enforceBoundaries({
                content,
                sizeOverride
            });
            if (!wasOpen && options.startFullscreen === true) toggleFullscreen(state, modalId, true);

            state.resources.requestAnimationFrame(() => {
                if (!isModalLayoutCurrent(state, modalId, layoutGeneration)) {
                    return;
                }
                if (state.fullscreenState.has(modalId)) {
                    return;
                }
                const rect = measureElementBorderBoxDimensions(content);
                enforceBoundaries({
                    content,
                    sizeOverride: rect.width > 0 ? { width: rect.width, height: rect.height } : null
                });
            });
        }
    } catch (error) {
        if (!wasOpen) {
            state.fullscreenState.delete(modalId);
            state.desktopOpenHeights.delete(modalId);
            dom.removeClass(content, 'is-fullscreen');
            resetSizeStyles(content);
            setModalOpenState(modal, false);
            releaseModalOwnership(state, ownership);
        }
        throw error;
    }

    rememberFocus(state, modalId, options.focusRestoreFallback);
    const entryAnimations = setModalOpenState(modal, true);
    const handoffAnimations = entryAnimations.length ? resolveExitingModalAnimations(modal) : [];
    const pendingEntry = { animations: entryAnimations.length ? entryAnimations : (state.pendingEntries.get(modalId)?.animations ?? []) };
    state.pendingEntries.set(modalId, pendingEntry);
    entryAnimations.forEach((animation) => {
        animation.pause();
        animation.currentTime = 0;
    });
    handoffAnimations.forEach((animation) => animation.pause());
    if (!wasOpen) {
        state.activeStack.push(modalId);
        notifyModalOpened(state);
        bindBack();
    }
    synchronizeModalStackAccessibility(state);
    modal.dispatchEvent(new CustomEvent('core.modal.open', { bubbles: true, detail: ownership }));
    state.resources.requestAnimationFrame(() => {
        state.resources.requestAnimationFrame(() => {
            handoffAnimations.forEach(resumePausedAnimation);
            if (state.pendingEntries.get(modalId) !== pendingEntry || !state.activeStack.includes(modalId) || state.ownership.get(modalId) !== ownership || ownership.signal.aborted) return;
            state.pendingEntries.delete(modalId);
            pendingEntry.animations.forEach(resumePausedAnimation);
        });
        try {
            if (!isModalLayoutCurrent(state, modalId, layoutGeneration) || state.ownership.get(modalId) !== ownership) return;
            if (ownership.owner.type !== 'global' && !ownership.owner.admission.isActive()) return;
            focusModalElement(state, modalId, layoutGeneration, config.initialFocusSelector, modal);
            if (isFunction(config.onOpen)) config.onOpen(modal, options);
        } finally {
            dom.flush();
        }
    });

    return true;
};

const closeModal = (state: ModalHostState, id: string, options: ModalCloseOptions = {}): boolean => {
    const modalId = normalizeModalId(id);
    const wasOpen = isOpen(state, modalId);
    const ownership = state.ownership.get(modalId);
    if (ownership && state.ownershipLifetimes.get(ownership)?.type === 'releasing') return false;
    if (!wasOpen && options.force !== true) {
        return false;
    }

    const modal = state.resolveModalElement(modalId) ?? state.ensureModalElement(modalId);
    if (options.force !== true && isUserInitiatedCloseReason(options.reason)) {
        const detail: ModalBeforeCloseDetail = {
            modalId,
            reason: options.reason
        };
        const allowed = modal.dispatchEvent(
            new CustomEvent<ModalBeforeCloseDetail>('core.modal.beforeClose', {
                bubbles: true,
                cancelable: true,
                detail
            })
        );
        if (!allowed || state.ownership.get(modalId) !== ownership) return false;
    }
    const config = state.registry.getConfig(modalId);
    state.pendingEntries.delete(modalId);
    advanceModalLayoutGeneration(state, modalId);
    state.dragState.delete(modalId);
    state.resizeState.delete(modalId);
    const contentElement = dom.resolve('.modal-content', modal);
    setModalOpenState(modal, false, () => {
        state.fullscreenState.delete(modalId);
        state.layoutOverrides.delete(modalId);
        state.desktopOpenHeights.delete(modalId);
        if (contentElement instanceof HTMLElement && config.presentation === 'window') {
            dom.removeClass(contentElement, 'is-fullscreen');
            dom.setStyles(contentElement, { animation: '', opacity: '', transition: '' });
            resetSizeStyles(contentElement);
            applyPosition(contentElement, { x: 0, y: 0 });
        }
    });
    state.activeStack = state.activeStack.filter((value) => value !== modalId);
    setBackDismissal(modal, null);
    const failures: Error[] = [];
    runCleanupStepCollectingFailure(() => synchronizeModalStackAccessibility(state), failures);
    const replacement = options.replacementFocusTarget;
    if (replacement?.isConnected) {
        for (const memory of state.focusMemory.values()) {
            if (modal.contains(memory.target)) memory.target = replacement;
        }
    }
    runCleanupStepCollectingFailure(() => modal.dispatchEvent(new Event('core.modal.close', { bubbles: true })), failures);

    if (wasOpen) runCleanupStepCollectingFailure(() => notifyModalClosed(state), failures);

    const hasReplacementOwnership = (): boolean => {
        const current = state.ownership.get(modalId);
        return current !== undefined && current !== ownership;
    };
    if (hasReplacementOwnership()) return true;
    if (isFunction(config.onClose)) runCleanupStepCollectingFailure(() => config.onClose?.(modal, options), failures);
    if (hasReplacementOwnership()) return true;
    const shouldRestore = options.restoreFocus ?? config.restoreFocus;
    if (shouldRestore) {
        runCleanupStepCollectingFailure(() => restoreModalFocus(state, modalId), failures);
    } else {
        state.focusMemory.delete(modalId);
    }
    if (ownership) releaseModalOwnership(state, ownership, failures);
    throwCollectedCleanupFailures(failures);
    return true;
};

const toggleModal = (state: ModalHostState, id: string, options: ModalOpenOptions, force: boolean | null = null): boolean => {
    const modalId = normalizeModalId(id);
    if (force === true) {
        return openModal(state, modalId, options);
    }
    if (force === false) {
        return closeModal(state, modalId);
    }
    return isOpen(state, modalId) ? closeModal(state, modalId) : openModal(state, modalId, options);
};

const closeOpenModals = (state: ModalHostState, options: ModalCloseOptions = {}, owner?: PresentationOwner): number => {
    const ownedModals = state.activeStack
        .slice()
        .reverse()
        .map((modalId) => ({ modalId, ownership: state.ownership.get(modalId) }));
    let closed = 0;
    for (const { modalId, ownership } of ownedModals) {
        if ((owner && ownership?.owner !== owner) || state.ownership.get(modalId) !== ownership) continue;
        if (closeModal(state, modalId, options)) {
            closed += 1;
        }
    }
    return closed;
};

export { closeModal, closeOpenModals, isOpen, openModal, registerModal, toggleModal };
