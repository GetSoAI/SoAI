/* SoAI - Notifications feature notification center WebSocket toasts [frontend/assets/ts/features/notifications/notificationCenterWebSocketToasts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { captureDesktopDelivery } from '@core/notifications/desktopDelivery.ts';
import { resolveNotificationText } from '@core/notifications/textResolution.ts';
import { getApiClient } from '@core/api/service.ts';
import { requireChatPagePresence } from '@core/chat/streamServiceAccess.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { MODEL_DOWNLOAD_NOTIFICATION_ID_PREFIX, STUDIO_NOTIFICATION_ID_PREFIX } from '@core/notifications/contracts.ts';
import { hasHandledOperationTask, markHandledOperationTask } from '@core/operationErrorNotifier.ts';
import { rememberNotificationIdentity } from '@core/ui/notifications/service.ts';
import { notificationTextRequiresUserAttention } from '@core/notifications/classification.ts';
import type { NotificationCreatedToast } from '@core/notifications/toastParsing.ts';
import { createWebSocketContractBinding, subscribeManagedWebSocketContracts } from '@core/realtime/websocketBatchSubscription.ts';
import { WEBSOCKET_EVENT_CONTRACTS } from '@core/realtime/eventcontracts/registry.ts';
import { getRouterOptional } from '@core/routing/router/routerRuntime.ts';
import { dismissPersistentNotificationsByDedupeKey, showNotification, showPersistentNotification } from '@core/ui/notifications/notifications.ts';

import { openConversationAttentionNotificationLink } from '@features/notifications/notificationCenterListClickHandling.ts';

const isUserAttentionToastForActiveConversation = (toast: NotificationCreatedToast): boolean => {
    if (!isUserAttentionToast(toast)) {
        return false;
    }
    if (!toast.link || toast.link.linkType !== 'conversation') {
        return false;
    }
    try {
        return requireChatPagePresence().isActivelyViewingConversation(toast.link.value);
    } catch (error) {
        errorHandler.warn('NotificationCenter', 'Failed to resolve chat presence for attention toast', ensureError(error));
        return false;
    }
};

const isUserAttentionToast = (toast: NotificationCreatedToast): boolean => {
    return notificationTextRequiresUserAttention(toast.titleText) || notificationTextRequiresUserAttention(toast.messageText);
};

const openAttentionToast = async (toast: NotificationCreatedToast): Promise<boolean> => {
    if (!toast.notificationId) {
        errorHandler.warn('NotificationCenter', 'Attention toast open requires a notification id', ensureError(new Error('Missing notification id')));
        return false;
    }
    try {
        await getApiClient().webui.notifications.open(toast.notificationId);
    } catch (error) {
        errorHandler.warn('NotificationCenter', 'Failed to mark attention notification opened from toast', ensureError(error));
        return false;
    }
    if (!toast.link || toast.link.linkType !== 'conversation') {
        return true;
    }
    return await openConversationAttentionNotificationLink({ conversationId: toast.link.value, notificationId: toast.notificationId });
};

const desktopCategory = (toast: NotificationCreatedToast): string => {
    if (isUserAttentionToast(toast)) return i18n.t('settings.preferences.behavior.attention');
    if (toast.notificationId.startsWith(MODEL_DOWNLOAD_NOTIFICATION_ID_PREFIX)) {
        if (toast.type === 'error') return i18n.t('notifications.download.failedGeneric');
        if (toast.type === 'success') return i18n.t('notifications.download.completed');
    }
    const title = toast.titleText;
    if (title.textType === 'template' && !('parameters' in title)) return resolveNotificationText(title);
    return i18n.t('header.notificationCenter.title');
};

const subscribeToNotifications = (): (() => void) => {
    return subscribeManagedWebSocketContracts({
        label: 'NotificationCenter',
        events: [
            createWebSocketContractBinding({
                contract: WEBSOCKET_EVENT_CONTRACTS.notification.created,
                invalidPayloadMessage: 'Notification created event payload is invalid',
                handler: (toast): void => {
                    captureDesktopDelivery()?.(toast.notificationId, desktopCategory(toast));
                    if (!consumers.has('center')) return;
                    if (toast.notificationId.startsWith(STUDIO_NOTIFICATION_ID_PREFIX) && document.visibilityState === 'visible' && getRouterOptional()?.getCurrentRoute()?.split(/[/?]/, 1)[0] === 'studio') {
                        rememberNotificationIdentity(toast.notificationId);
                        return;
                    }
                    if (isUserAttentionToastForActiveConversation(toast)) {
                        return;
                    }
                    if (isUserAttentionToast(toast) && toast.link?.linkType === 'conversation' && toast.notificationId) {
                        showPersistentNotification({
                            dedupeKey: toast.notificationId,
                            message: toast.resolvedMessage,
                            type: toast.type,
                            buttons: [
                                {
                                    text: i18n.t('header.notificationCenter.actions.open'),
                                    variant: 'warning',
                                    action: async (): Promise<boolean> => {
                                        return await openAttentionToast(toast);
                                    }
                                }
                            ]
                        });
                        return;
                    }
                    const taskId = toast.notificationId.startsWith(MODEL_DOWNLOAD_NOTIFICATION_ID_PREFIX) ? toast.notificationId.slice(MODEL_DOWNLOAD_NOTIFICATION_ID_PREFIX.length) : null;
                    if (taskId && hasHandledOperationTask(taskId)) {
                        rememberNotificationIdentity(toast.notificationId);
                        return;
                    }
                    showNotification(toast.resolvedMessage, toast.type, null, toast.notificationId || undefined);
                    if (taskId) markHandledOperationTask(taskId);
                }
            }),
            createWebSocketContractBinding({
                contract: WEBSOCKET_EVENT_CONTRACTS.notification.markedRead,
                invalidPayloadMessage: 'Notifications marked-read event payload is invalid',
                handler: (event): void => {
                    if (consumers.has('center')) dismissPersistentNotificationsByDedupeKey(event.notificationIds);
                }
            }),
            createWebSocketContractBinding({
                contract: WEBSOCKET_EVENT_CONTRACTS.notification.deleted,
                invalidPayloadMessage: 'Notification deleted event payload is invalid',
                handler: (event): void => {
                    if (consumers.has('center')) dismissPersistentNotificationsByDedupeKey(event.notificationIds);
                }
            })
        ]
    });
};

let unsubscribe: (() => void) | null = null;
type Consumer = 'center' | 'session';
const consumers = new Set<Consumer>();

const bindNotificationCenterWebSocketToasts = (consumer: Consumer = 'center'): (() => void) => {
    unsubscribe ??= subscribeToNotifications();
    consumers.add(consumer);
    return () => {
        consumers.delete(consumer);
        if (!consumers.size) {
            unsubscribe?.();
            unsubscribe = null;
        }
    };
};

export { bindNotificationCenterWebSocketToasts };
