/* SoAI - Mobile chat avatar floating-state frame runtime [frontend/assets/ts/features/chat/chatuimanager/mobileAvatarFloatingRuntime.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';
import { measureUiViewport, measureViewportBox } from '@core/layout/elementGeometry.ts';
import { interfaceScaleFactorFromScope } from '@core/layout/interfaceScale.ts';
import { observeUiViewport } from '@core/layout/uiViewportObservation.ts';
import { dom } from '@core/dom/dom.ts';
import { acquireMainTimelineCoordinator } from '@features/chat/mainTimelineCoordinator.ts';

type AvatarMessagePair = {
    avatar: HTMLElement;
    message: HTMLElement;
};

type AvatarFloatingMeasurement = {
    avatar: HTMLElement;
    floating: boolean;
};

type MobileAvatarFloatingRuntime = {
    schedule: () => void;
    syncImmediately: () => void;
    dispose: () => void;
};

const AVATAR_FLOATING_CLASS = 'is-floating';
const FLOATING_AVATAR_MESSAGE_SELECTOR = '.chat-message:not(.user, .assistant)';
const FLOATING_AVATAR_SELECTOR = `${FLOATING_AVATAR_MESSAGE_SELECTOR} > .message-avatar`;
const AVATAR_FADE_MAX_WIDTH_PX = 768;
const FRAME_KEY = 'mobile-avatar-floating';
const FLOATING_POSITION_TOLERANCE_PX = 1;

const classMutationChangesSelectorMembership = (mutation: MutationRecord): boolean => {
    if (mutation.type !== 'attributes' || mutation.attributeName !== 'class' || !(mutation.target instanceof HTMLElement)) {
        return false;
    }
    const oldClasses = new Set((mutation.oldValue ?? '').split(/\s+/).filter(Boolean));
    const wasAvatar = oldClasses.has('message-avatar');
    const isAvatar = mutation.target.classList.contains('message-avatar');
    const wasMessage = oldClasses.has('chat-message') && !oldClasses.has('user') && !oldClasses.has('assistant');
    const isMessage = mutation.target.matches(FLOATING_AVATAR_MESSAGE_SELECTOR);
    return wasAvatar !== isAvatar || wasMessage !== isMessage;
};

const nodeContainsAvatarStructure = (node: Node): boolean => {
    if (!(node instanceof Element)) {
        return false;
    }
    if (node.classList.contains('message-avatar')) {
        return true;
    }
    return dom.resolve(FLOATING_AVATAR_SELECTOR, node) !== null;
};

const mutationChangesAvatarStructure = (mutation: MutationRecord): boolean => {
    if (classMutationChangesSelectorMembership(mutation)) {
        return true;
    }
    if (mutation.type !== 'childList') {
        return false;
    }
    return [...Array.from(mutation.addedNodes), ...Array.from(mutation.removedNodes)].some(nodeContainsAvatarStructure);
};

const createMobileAvatarFloatingRuntime = (messagesArea: HTMLElement, messagesRoot: HTMLElement, owner: PresentationOwner): MobileAvatarFloatingRuntime => {
    const coordinator = acquireMainTimelineCoordinator(messagesArea, messagesRoot, owner);
    let cachedPairs: readonly AvatarMessagePair[] | null = null;
    let avatarFadeEnabled = measureUiViewport(messagesArea).width <= AVATAR_FADE_MAX_WIDTH_PX;
    let isDisposed = false;

    const resolvePairs = (): readonly AvatarMessagePair[] => {
        if (cachedPairs) {
            return cachedPairs;
        }
        const pairs: AvatarMessagePair[] = [];
        for (const candidate of dom.resolveAll(FLOATING_AVATAR_SELECTOR, messagesArea)) {
            if (candidate instanceof HTMLElement && candidate.parentElement instanceof HTMLElement) {
                pairs.push({ avatar: candidate, message: candidate.parentElement });
            }
        }
        cachedPairs = pairs;
        return pairs;
    };

    const measure = (): readonly AvatarFloatingMeasurement[] | null => {
        if (isDisposed || !messagesArea.isConnected) {
            return null;
        }
        const pairs = resolvePairs();
        if (pairs.length === 0) return null;
        const containerRect = measureViewportBox(messagesArea);
        const scale = interfaceScaleFactorFromScope(messagesArea);
        const measurements: AvatarFloatingMeasurement[] = [];
        for (const { avatar, message } of pairs) {
            const messageRect = measureViewportBox(message);
            let floating = false;
            if (messageRect.bottom > containerRect.top && messageRect.top < containerRect.bottom) {
                const avatarRect = measureViewportBox(avatar);
                floating = avatarRect.top / scale > messageRect.top / scale + FLOATING_POSITION_TOLERANCE_PX && avatarRect.bottom > containerRect.top && avatarRect.top < containerRect.bottom;
            }
            if (floating !== avatar.classList.contains(AVATAR_FLOATING_CLASS)) measurements.push({ avatar, floating });
        }
        return measurements;
    };

    const apply = (measurements: readonly AvatarFloatingMeasurement[] | null): void => {
        if (!measurements || isDisposed) {
            return;
        }
        for (const measurement of measurements) {
            measurement.avatar.classList.toggle(AVATAR_FLOATING_CLASS, measurement.floating);
        }
    };

    const schedule = (): void => {
        if (isDisposed || !avatarFadeEnabled || cachedPairs?.length === 0) {
            return;
        }
        coordinator.scheduleFrame(FRAME_KEY, () => {
            const measurements = measure();
            return measurements ? () => apply(measurements) : null;
        });
    };

    const clearFloatingAvatars = (): void => {
        for (const avatar of dom.resolveAll(`.chat-message > .message-avatar.${AVATAR_FLOATING_CLASS}`, messagesArea)) avatar.classList.remove(AVATAR_FLOATING_CLASS);
        cachedPairs = null;
    };
    const viewportDisposer = observeUiViewport(messagesArea, () => {
        const nextAvatarFadeEnabled = measureUiViewport(messagesArea).width <= AVATAR_FADE_MAX_WIDTH_PX;
        if (nextAvatarFadeEnabled === avatarFadeEnabled) return;
        avatarFadeEnabled = nextAvatarFadeEnabled;
        if (avatarFadeEnabled) schedule();
        else {
            coordinator.cancelFrame(FRAME_KEY);
            clearFloatingAvatars();
        }
    });

    const mutationDisposer = coordinator.subscribeMutations((mutations) => {
        if (cachedPairs !== null && mutations.some(mutationChangesAvatarStructure)) {
            cachedPairs = null;
            schedule();
        } else if (mutations.some((mutation) => mutation.target === messagesArea)) {
            schedule();
        }
    });
    const resizeTargets = new Set<Element>([messagesArea, messagesRoot]);
    const resizeDisposers = Array.from(resizeTargets, (target) => coordinator.observeResize(target));
    const resizeDisposer = coordinator.subscribeResize((entries) => {
        if (entries.some((entry) => resizeTargets.has(entry.target))) schedule();
    });

    return {
        schedule,
        syncImmediately: () => {
            if (avatarFadeEnabled) apply(measure());
        },
        dispose: () => {
            if (isDisposed) {
                return;
            }
            isDisposed = true;
            coordinator.cancelFrame(FRAME_KEY);
            viewportDisposer();
            mutationDisposer();
            resizeDisposer();
            for (const disposeResize of resizeDisposers) disposeResize();
            clearFloatingAvatars();
            coordinator.release();
        }
    };
};

export { createMobileAvatarFloatingRuntime };
export type { MobileAvatarFloatingRuntime };
