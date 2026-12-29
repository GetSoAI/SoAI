/* SoAI - Desktop notification permission admission [frontend/assets/ts/core/notifications/desktopPermission.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dispatchCustomEvent, getGlobalScope, getWindow } from '@core/environment/public.ts';

export const DESKTOP_PERMISSION_CHANGED = 'soai:desktopPermission:changed';
let pending: Promise<NotificationPermission> | null = null;

export const desktopPermission = (): NotificationPermission | 'unavailable' | 'pending' => {
    if (pending) return 'pending';
    const notifications = getGlobalScope().Notification;
    return getWindow().isSecureContext && typeof notifications === 'function' && typeof notifications.requestPermission === 'function' ? notifications.permission : 'unavailable';
};

export const requestDesktopPermission = async (): Promise<NotificationPermission> => {
    if (pending) return 'default';
    pending = getGlobalScope().Notification.requestPermission();
    try {
        dispatchCustomEvent(DESKTOP_PERMISSION_CHANGED, null);
        return await pending;
    } finally {
        pending = null;
        dispatchCustomEvent(DESKTOP_PERMISSION_CHANGED, null);
    }
};
