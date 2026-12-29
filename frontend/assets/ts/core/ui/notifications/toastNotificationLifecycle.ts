/* SoAI - Toast presence, dismissal and timer ownership [frontend/assets/ts/core/ui/notifications/toastNotificationLifecycle.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { exitWithPresence } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { isNotificationDismissed } from '@core/ui/notifications/service.ts';
import type { NotificationTimerControls } from '@core/ui/notifications/types.ts';

const syncToastMotionOrigin = (notification: HTMLElement): void => {
    notification.style.setProperty('--presence-translate-from', `0 calc(-100% - ${notification.offsetTop}px - var(--header-menu-gap))`);
};

interface NotificationLifecycleController {
    dismiss: () => void;
    pauseAutoDismiss: () => void;
    resumeAutoDismiss: () => void;
    setTimerControls: (timerControls: NotificationTimerControls) => void;
}

const notificationLifecycles = new WeakMap<HTMLElement, NotificationLifecycleController>();

const createNotificationLifecycleController = (options: { notification: HTMLElement; onRemove?: () => void }): NotificationLifecycleController => {
    let removed = false;
    let closing = false;
    let pointerInside = false;
    let focusInside = false;
    let autoDismissPaused = false;
    let timerControls: NotificationTimerControls | null = null;

    const remove = (): void => {
        if (removed) {
            return;
        }
        removed = true;
        timerControls?.clear();
        notificationLifecycles.delete(options.notification);
        dom.remove(options.notification);
        options.onRemove?.();
    };

    const dismiss = (): void => {
        if (removed || closing) {
            return;
        }
        closing = true;
        timerControls?.clear();
        syncToastMotionOrigin(options.notification);
        dom.addClass(options.notification, 'ui-notification--closing');
        exitWithPresence(options.notification, null, remove);
    };

    const isAutoDismissBlocked = (): boolean => pointerInside || focusInside || options.notification.classList.contains('ui-notification--expanded');

    const pauseAutoDismiss = (): void => {
        autoDismissPaused = true;
        timerControls?.pause();
    };
    const resumeAutoDismiss = (): void => {
        if (removed || closing) return;
        if (isAutoDismissBlocked()) {
            pauseAutoDismiss();
            return;
        }
        autoDismissPaused = false;
        timerControls?.resume();
    };
    options.notification.addEventListener('mouseenter', () => {
        pointerInside = true;
        timerControls?.resetPaused();
        pauseAutoDismiss();
    });
    options.notification.addEventListener('mouseleave', () => {
        pointerInside = false;
        resumeAutoDismiss();
    });
    options.notification.addEventListener('focusin', () => {
        focusInside = true;
        pauseAutoDismiss();
    });
    options.notification.addEventListener('focusout', (event) => {
        focusInside = event.relatedTarget instanceof Node && options.notification.contains(event.relatedTarget);
        resumeAutoDismiss();
    });

    const controller: NotificationLifecycleController = {
        dismiss,
        pauseAutoDismiss,
        resumeAutoDismiss,
        setTimerControls: (nextTimerControls: NotificationTimerControls): void => {
            timerControls = nextTimerControls;
            pointerInside = pointerInside || options.notification.matches(':hover');
            focusInside = options.notification.contains(options.notification.ownerDocument.activeElement);
            if (pointerInside) timerControls.resetPaused();
            if (autoDismissPaused || isAutoDismissBlocked()) pauseAutoDismiss();
        }
    };
    notificationLifecycles.set(options.notification, controller);
    return controller;
};

const dismissNotificationWithFade = (notification: HTMLElement): boolean => {
    if (isNotificationDismissed(notification)) {
        return false;
    }
    const lifecycle = notificationLifecycles.get(notification);
    if (!lifecycle) throw new Error('Notification lifecycle is unavailable');
    lifecycle.dismiss();
    return true;
};

export { createNotificationLifecycleController, dismissNotificationWithFade, syncToastMotionOrigin };
