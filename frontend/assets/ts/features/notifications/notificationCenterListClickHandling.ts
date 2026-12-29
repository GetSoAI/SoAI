/* SoAI - Notifications feature notification center list click handling [frontend/assets/ts/features/notifications/notificationCenterListClickHandling.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { GlobalPresentationOwner, PageMountScope } from '@core/routing/router/types.ts';
import { dom } from '@core/dom/dom.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { buildChatConversationRoute } from '@core/chat/chatRoutes.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { getRouteFromHash } from '@core/routing/router/actions.ts';
import { AUTOMATION_RUN_QUERY_KEY } from '@core/routeregistry/reconstruction.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { setNotificationAttentionIntent } from '@core/notifications/attentionIntent.ts';
import { notificationRecordRequiresUserAttention } from '@core/notifications/classification.ts';
import type { NotificationRecord, NotificationsListResponse } from '@core/notifications/types.ts';
import { requireRouter } from '@core/routing/router/routerRuntime.ts';
import { securityApi } from '@core/security/public.ts';
import { confirmExternalLink } from '@core/ui/modals/dialogs/externalLinkNavigation.ts';
import { isNode } from '@core/typeGuards.ts';

const handleNotificationLink = (link: { linkType: string; value: string }, onHide: () => void, owner: GlobalPresentationOwner): void => {
    terminateHandledPromise(
        (async (): Promise<void> => {
            try {
                if (link.linkType === 'conversation') {
                    const router = requireRouter();
                    onHide();
                    await router.navigate(buildChatConversationRoute(link.value));
                } else if (link.linkType === 'automation_run') {
                    const router = requireRouter();
                    onHide();
                    await router.navigate('automation', { pushState: true, query: { [AUTOMATION_RUN_QUERY_KEY]: link.value } });
                } else if (link.linkType === 'url') {
                    const sanitized = securityApi.sanitizeUrl(link.value, { allowRelative: true, allowBlob: false, allowDataImage: false });
                    if (!sanitized) throw new Error('Notification link URL is invalid');
                    const externalUrl = securityApi.sanitizeAbsoluteHttpUrl(sanitized);
                    if (externalUrl) {
                        onHide();
                        await confirmExternalLink(owner, externalUrl);
                        return;
                    }
                    const router = requireRouter();
                    const route = sanitized.startsWith('#') ? getRouteFromHash(sanitized) : sanitized;
                    if (!route || !router.parseRoute(route)) throw new Error('Notification link route is invalid');
                    onHide();
                    await router.navigate(route);
                }
            } catch (error) {
                if (!isAbortError(error)) errorHandler.warn('NotificationCenter', 'Failed to open notification link', ensureError(error));
            }
        })()
    );
};

const openConversationAttentionNotificationLink = async ({ conversationId, notificationId, onHide }: { conversationId: string; notificationId: string; onHide?: () => void }): Promise<boolean> => {
    const targetRoute = buildChatConversationRoute(conversationId);
    const router = requireRouter();
    const focusedMount = (): PageMountScope | null => router.pagePanes.getFocusedPane()?.outlet.peekPageHost()?.getCurrentMountScope() ?? null;
    let destination: PageMountScope | null = null;
    const release = setNotificationAttentionIntent({ conversationId, notificationId }, () => router.getCurrentRoute() === targetRoute && (destination === null || destination === focusedMount()));
    let reached = false;
    try {
        onHide?.();
        await router.navigate(targetRoute);
        destination = focusedMount();
        reached = router.getCurrentRoute() === targetRoute && destination?.admission.isActive() === true && router.pagePanes.getFocusedPane()?.outlet.getState?.() === 'ready';
        return reached;
    } catch (error) {
        if (!isAbortError(error)) errorHandler.warn('NotificationCenter', 'Failed to navigate to attention notification conversation', ensureError(error));
        return false;
    } finally {
        if (!reached) release();
    }
};

const handleNotificationEntryClick = (owner: GlobalPresentationOwner, entryElement: HTMLElement, snapshot: NotificationsListResponse | null, event: Event, onHide: () => void, onOpenAttention: (record: NotificationRecord) => void, onToggleExpanded: (notificationId: string) => void): void => {
    const notificationId = entryElement.dataset['notificationId']?.trim() ?? '';
    if (!notificationId) {
        throw new Error('Notification item click missing notification id');
    }
    const record = snapshot ? snapshot.notifications.find((candidate) => candidate.id === notificationId) : null;
    if (!record) {
        return;
    }
    if (!notificationRecordRequiresUserAttention(record)) {
        if (record.link) {
            event.preventDefault();
            event.stopPropagation();
            handleNotificationLink(record.link, onHide, owner);
            return;
        }
        event.preventDefault();
        event.stopPropagation();
        const isExpanded = entryElement.classList.contains('notification-item--expanded');
        const messageElement = dom.resolve('.notification-item-message-content', entryElement);
        const hasOverflow = messageElement instanceof HTMLElement && messageElement.scrollHeight > messageElement.clientHeight;
        if (isExpanded || hasOverflow) {
            onToggleExpanded(notificationId);
        }
        return;
    }
    const link = record ? record.link : null;
    if (!link) {
        return;
    }
    event.preventDefault();
    event.stopPropagation();
    onOpenAttention(record);
};

const handleNotificationDeleteClick = (button: HTMLElement, event: Event, onDelete: (notificationId: string) => void): void => {
    event.stopPropagation();
    const notificationId = button.dataset['notificationId']?.trim() ?? '';
    if (!notificationId) {
        throw new Error('Notification delete button missing notification id');
    }
    onDelete(notificationId);
};

const handleNotificationExpandClick = (button: HTMLElement, event: Event, onToggleExpanded: (notificationId: string) => void): void => {
    event.preventDefault();
    event.stopPropagation();
    const notificationId = button.dataset['notificationId']?.trim() ?? '';
    if (!notificationId) {
        throw new Error('Notification expand button missing notification id');
    }
    onToggleExpanded(notificationId);
};

const handleNotificationCenterListClick = (inputArguments: { owner: GlobalPresentationOwner; listElement: HTMLElement; event: Event; snapshot: NotificationsListResponse | null; onHide: () => void; onDelete: (notificationId: string) => void; onOpenAttention: (record: NotificationRecord) => void; onToggleExpanded: (notificationId: string) => void }): void => {
    const target = inputArguments.event.target;
    if (!isNode(target)) {
        throw new Error('NotificationCenter received click event with non-node target');
    }
    if (!(target instanceof Element)) {
        return;
    }
    if (!inputArguments.listElement.contains(target)) {
        return;
    }

    const deleteButton = target.closest('.notification-delete-btn');
    if (deleteButton instanceof HTMLElement) {
        handleNotificationDeleteClick(deleteButton, inputArguments.event, inputArguments.onDelete);
        return;
    }

    const expandButton = target.closest('.notification-expand-btn');
    if (expandButton instanceof HTMLElement) {
        handleNotificationExpandClick(expandButton, inputArguments.event, inputArguments.onToggleExpanded);
        return;
    }

    const entryElement = target.closest('.notification-item');
    if (!(entryElement instanceof HTMLElement)) {
        return;
    }
    handleNotificationEntryClick(inputArguments.owner, entryElement, inputArguments.snapshot, inputArguments.event, inputArguments.onHide, inputArguments.onOpenAttention, inputArguments.onToggleExpanded);
};

export { handleNotificationCenterListClick, handleNotificationLink, openConversationAttentionNotificationLink };
