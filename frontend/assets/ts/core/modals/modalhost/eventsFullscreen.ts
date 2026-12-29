/* SoAI - Shared modals events fullscreen [frontend/assets/ts/core/modals/modalhost/eventsFullscreen.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { dom } from '@core/dom/dom.ts';
import { i18n } from '@core/i18n/index.ts';
import { MODAL_HEADER_CLOSE_SELECTOR, MODAL_HEADER_FULLSCREEN_SELECTOR, createModalHeaderButtonElement, renderModalHeaderButtonIcon } from '@core/modals/headerButtons.ts';
import { applyPosition, clampPosition, readModalPosition } from '@core/modals/modalhost/effects.ts';
import { advanceModalLayoutGeneration, isModalLayoutCurrent } from '@core/modals/modalhost/layoutGeneration.ts';
import { resolveContentSizeLimits } from '@core/modals/modalhost/sizePolicy.ts';
import { shouldShowFullscreenControl } from '@core/modals/modalhost/layoutPolicy.ts';
import type { ModalHostState } from '@core/modals/modalhost/contracts.ts';
import type { Position } from '@core/modals/types.ts';

const EXPAND_ICON = 'modal-expand';
const RESTORE_ICON = 'modal-restore';
const TRANSITION_DURATION_MS = 150;

const resolveFullscreenTransition = (content: HTMLElement): string => {
    const duration = scaleAnimationDurationMs(TRANSITION_DURATION_MS, content);
    return `width ${duration}ms ease, height ${duration}ms ease, transform ${duration}ms ease`;
};

const beginFullscreenTransition = (state: ModalHostState, content: HTMLElement, transition: string): (() => void) => {
    const previous = state.fullscreenTransitions.get(content);
    if (previous) {
        previous.abort();
        state.resources.untrack(previous);
    }
    const events = new AbortController();
    state.fullscreenTransitions.set(content, events);
    state.resources.track(events, (controller) => {
        controller.abort();
        state.fullscreenTransitions.delete(content);
    });
    let layoutPainted = false;
    const settle = (event?: Event): void => {
        if (!layoutPainted || events.signal.aborted || (event && event.target !== content)) return;
        if (content.getAnimations().some((animation) => animation instanceof CSSTransition && animation.playState !== 'finished' && animation.playState !== 'idle')) return;
        events.abort();
        state.resources.untrack(events);
        state.fullscreenTransitions.delete(content);
        dom.setStyle(content, 'transition', '');
    };
    content.addEventListener('transitionend', settle, { signal: events.signal });
    content.addEventListener('transitioncancel', settle, { signal: events.signal });
    dom.setStyle(content, 'transition', transition);
    return () => {
        state.resources.requestAnimationFrame(() => {
            if (events.signal.aborted) return;
            state.resources.requestAnimationFrame(() => {
                layoutPainted = true;
                settle();
            });
        });
    };
};

const getModalElement = (id: string): Element | null => {
    const modalId = id ? id.trim() : '';
    return modalId ? dom.resolve(`#${modalId}`) : null;
};

const setFullscreenButtonState = (button: HTMLElement, fullscreen: boolean): void => {
    const pressed = String(fullscreen);
    if (button.getAttribute('aria-pressed') === pressed) return;
    button.setAttribute('aria-pressed', pressed);
    const icon = fullscreen ? RESTORE_ICON : EXPAND_ICON;
    dom.setHTML(button, renderModalHeaderButtonIcon(icon, { width: 18, height: 18 }), { escape: false });
};

const applyFullscreenLayout = (state: ModalHostState, modalId: string, content: HTMLElement, transition: string): boolean => {
    const config = state.registry.getConfig(modalId);
    if (!config || !config.allowFullscreen) {
        return false;
    }

    const limits = resolveContentSizeLimits(content, config, state.isMobileViewportState);
    const bounded = clampPosition({
        content,
        position: { x: 0, y: 0 },
        sizeOverride: { width: limits.maxWidth, height: limits.maxHeight }
    });

    const scheduleSettlement = beginFullscreenTransition(state, content, transition);
    dom.setStyles(content, {
        width: `${limits.maxWidth}px`,
        height: `${limits.maxHeight}px`,
        minWidth: `${limits.minWidth}px`,
        minHeight: `${limits.minHeight}px`,
        maxWidth: `${limits.maxWidth}px`,
        maxHeight: `${limits.maxHeight}px`
    });
    applyPosition(content, bounded);
    dom.addClass(content, 'is-fullscreen');
    scheduleSettlement();
    return true;
};

const toggleFullscreen = (state: ModalHostState, modalId: string, immediate = false): boolean => {
    const modalElement = getModalElement(modalId);
    if (!modalElement || !(modalElement instanceof HTMLElement)) {
        return false;
    }

    const config = state.registry.getConfig(modalId);
    if (!config || !shouldShowFullscreenControl(config, state.isMobileViewportState)) {
        return false;
    }

    const isFullscreen = state.fullscreenState.has(modalId);
    const content = dom.resolve('.modal-content', modalElement);
    const toggleButton = dom.resolve(MODAL_HEADER_FULLSCREEN_SELECTOR, modalElement);

    if (!content || !toggleButton || !(content instanceof HTMLElement) || !(toggleButton instanceof HTMLElement)) {
        return false;
    }

    if (isFullscreen) {
        exitFullscreen(state, modalId, content, toggleButton);
        return false;
    } else {
        enterFullscreen(state, modalId, content, toggleButton, immediate);
        return true;
    }
};

const enterFullscreen = (state: ModalHostState, modalId: string, content: HTMLElement, toggleButton: HTMLElement, immediate: boolean): void => {
    const currentPosition = readModalPosition(content);
    const generation = advanceModalLayoutGeneration(state, modalId);

    state.fullscreenState.set(modalId, {
        previousPosition: currentPosition,
        previousSize: { width: content.offsetWidth, height: content.offsetHeight }
    });

    if (immediate) applyFullscreenLayout(state, modalId, content, 'none');
    else {
        state.resources.requestAnimationFrame(() => {
            if (!isModalLayoutCurrent(state, modalId, generation) || !state.fullscreenState.has(modalId)) return;
            applyFullscreenLayout(state, modalId, content, resolveFullscreenTransition(content));
        });
    }

    setFullscreenButtonState(toggleButton, true);
};

const exitFullscreen = (state: ModalHostState, modalId: string, content: HTMLElement, toggleButton: HTMLElement, immediate = false, forcedPosition?: Position): void => {
    const savedState = state.fullscreenState.get(modalId);
    if (!savedState) {
        return;
    }
    const generation = advanceModalLayoutGeneration(state, modalId);

    const scheduleSettlement = beginFullscreenTransition(state, content, immediate ? 'none' : resolveFullscreenTransition(content));
    const restoredPosition = forcedPosition ?? savedState.previousPosition;
    const restoredX = restoredPosition.x;
    const restoredY = restoredPosition.y;

    const restoreStyles = (): void => {
        if (!isModalLayoutCurrent(state, modalId, generation)) {
            scheduleSettlement();
            return;
        }
        dom.setStyles(content, {
            width: `${savedState.previousSize.width}px`,
            height: `${savedState.previousSize.height}px`
        });
        applyPosition(content, { x: restoredX, y: restoredY });
        scheduleSettlement();
    };

    dom.removeClass(content, 'is-fullscreen');

    if (immediate) {
        restoreStyles();
    } else {
        state.resources.requestAnimationFrame(restoreStyles);
    }

    setFullscreenButtonState(toggleButton, false);

    state.fullscreenState.delete(modalId);
    state.desktopOpenHeights.set(modalId, savedState.previousSize.height);
    state.storage.setModalState(modalId, { size: { width: savedState.previousSize.width, height: savedState.previousSize.height } });
};

const syncFullscreenButton = (state: ModalHostState, modalId: string, modalElement: HTMLElement): void => {
    const config = state.registry.getConfig(modalId);
    if (!config || !shouldShowFullscreenControl(config, state.isMobileViewportState)) {
        const existingToggle = dom.resolve(MODAL_HEADER_FULLSCREEN_SELECTOR, modalElement);
        if (existingToggle instanceof HTMLElement) {
            existingToggle.remove();
        }
        return;
    }

    const closeButton = dom.resolve(MODAL_HEADER_CLOSE_SELECTOR, modalElement);
    if (!closeButton || !(closeButton instanceof HTMLElement)) {
        return;
    }

    const existingToggle = dom.resolve(MODAL_HEADER_FULLSCREEN_SELECTOR, modalElement);
    const toggleButton = existingToggle instanceof HTMLElement ? existingToggle : createModalHeaderButtonElement({ role: 'fullscreen', label: i18n.t('common.fullscreen.toggle'), modalId });
    setFullscreenButtonState(toggleButton, state.fullscreenState.has(modalId));
    if (!(existingToggle instanceof HTMLElement)) closeButton.after(toggleButton);
};

export { applyFullscreenLayout, exitFullscreen, getModalElement, syncFullscreenButton, toggleFullscreen };
