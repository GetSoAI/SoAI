/* SoAI - Shared UI toast notification interactions [frontend/assets/ts/core/ui/notifications/toastNotificationInteractions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { animatePresenceMorph, measurePresenceSize, setPresenceHidden, insertWithPresence, stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { toTrustedUiHtml } from '@core/security/public.ts';
import { renderDropdownChevron } from '@core/ui/dropdown/chevron.ts';
import { getIconFromStringSync } from '@core/ui/icons/iconservice/public.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { closest, dom } from '@core/dom/dom.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { bindToastNotificationSwipeDismissal } from '@core/ui/notifications/toastNotificationSwipe.ts';
import type { NotificationInteractionLifecycle } from '@core/ui/notifications/types.ts';

const TOAST_COLLAPSING_ATTRIBUTE = 'data-toast-collapsing';
const expansionMotions = new WeakMap<HTMLElement, Animation>();

const NOTIFICATION_CLICK_SUPPRESSION_MS = 350;
const NOTIFICATION_DOUBLE_CLICK_DELAY_MS = 300;
const NOTIFICATION_EXPANSION_MEASUREMENT_TOLERANCE_PX = 1;

interface ToastNotificationInteractionOptions {
    notification: HTMLElement;
    lifecycle: NotificationInteractionLifecycle;
    copyNotificationMessage: (message: string) => Promise<void>;
}

const isNotificationControlTarget = (target: EventTarget | null): boolean => {
    if (!(target instanceof Element)) {
        return false;
    }
    return closest(target, '.ui-notification__close, .ui-notification__actions, button, a, input, select, textarea') !== null;
};

const resolveMessageElement = (notification: HTMLElement): HTMLElement | null => {
    const message = dom.resolve('.ui-notification__message', notification);
    return message instanceof HTMLElement ? message : null;
};

const resolveNotificationMessage = (notification: HTMLElement): string => resolveMessageElement(notification)?.textContent?.trim() ?? '';

const hasHiddenMessageContent = (notification: HTMLElement): boolean => {
    const message = resolveMessageElement(notification);
    if (!message) {
        return false;
    }
    const wasExpanded = dom.hasClass(notification, 'ui-notification--expanded');
    const wasCollapsing = notification.hasAttribute(TOAST_COLLAPSING_ATTRIBUTE);
    notification.removeAttribute(TOAST_COLLAPSING_ATTRIBUTE);
    if (wasExpanded) {
        dom.removeClass(notification, 'ui-notification--expanded');
    }
    const hasHiddenContent = message.scrollHeight > message.clientHeight + NOTIFICATION_EXPANSION_MEASUREMENT_TOLERANCE_PX || message.scrollWidth > message.clientWidth + NOTIFICATION_EXPANSION_MEASUREMENT_TOLERANCE_PX;
    if (wasExpanded) {
        dom.addClass(notification, 'ui-notification--expanded');
    }
    if (wasCollapsing) notification.setAttribute(TOAST_COLLAPSING_ATTRIBUTE, 'true');
    return hasHiddenContent;
};

const animateToastExpansion = (notification: HTMLElement, expanded: boolean): void => {
    const previousSize = measurePresenceSize(notification);
    expansionMotions.delete(notification);
    stopPresenceAnimation(notification);
    notification.removeAttribute(TOAST_COLLAPSING_ATTRIBUTE);
    dom.toggleClass(notification, 'ui-notification--expanded', expanded);
    dom.setAttribute(notification, 'aria-expanded', String(expanded));
    const nextSize = measurePresenceSize(notification);
    const animation = previousSize && nextSize ? animatePresenceMorph(notification, previousSize, nextSize, { fadeChildren: false, preserveWrapping: true }) : null;
    if (!animation) return;
    if (!expanded) notification.setAttribute(TOAST_COLLAPSING_ATTRIBUTE, 'true');
    expansionMotions.set(notification, animation);
    const complete = (): void => {
        animation.removeEventListener('finish', complete);
        animation.removeEventListener('cancel', complete);
        if (expansionMotions.get(notification) !== animation) return;
        expansionMotions.delete(notification);
        notification.removeAttribute(TOAST_COLLAPSING_ATTRIBUTE);
    };
    animation.addEventListener('finish', complete);
    animation.addEventListener('cancel', complete);
};

const selectionBelongsToNotification = (notification: HTMLElement, selection: Selection): boolean => {
    if (selection.rangeCount <= 0) {
        return false;
    }
    const range = selection.getRangeAt(0);
    const commonAncestor = range.commonAncestorContainer;
    if (commonAncestor instanceof Element) {
        return notification.contains(commonAncestor);
    }
    const parentElement = commonAncestor.parentElement;
    return parentElement instanceof HTMLElement && notification.contains(parentElement);
};

const hasActiveNotificationTextSelection = (notification: HTMLElement): boolean => {
    const selection = window.getSelection();
    return Boolean(selection && selection.toString().trim().length > 0 && selectionBelongsToNotification(notification, selection));
};

const syncExpansionButton = (notification: HTMLElement): void => {
    const button = dom.resolve('.ui-notification__expand', notification);
    if (!(button instanceof HTMLButtonElement)) return;
    const expanded = dom.hasClass(notification, 'ui-notification--expanded');
    const label = expanded ? i18n.t('common.collapse') : i18n.t('common.expand');
    button.setAttribute('aria-expanded', String(expanded));
    button.setAttribute('aria-label', label);
    setTooltipText(button, label);
    setPresenceHidden(button, !dom.hasClass(notification, 'ui-notification--expandable'));
};

const refreshToastNotificationInteractivity = (notification: HTMLElement): void => {
    const expandable = hasHiddenMessageContent(notification);
    dom.toggleClass(notification, 'ui-notification--expandable', expandable);
    if (!expandable && dom.hasClass(notification, 'ui-notification--expanded')) {
        dom.removeClass(notification, 'ui-notification--expanded');
        dom.setAttribute(notification, 'aria-expanded', 'false');
    }
    syncExpansionButton(notification);
};

const bindToastNotificationInteractions = (options: ToastNotificationInteractionOptions): void => {
    const { notification, lifecycle, copyNotificationMessage } = options;
    let suppressNextClick = false;
    let suppressNextClickTimer: ReturnType<typeof setTimeout> | null = null;
    let pendingSingleClickTimer: ReturnType<typeof setTimeout> | null = null;

    const canInteract = (): boolean => notification.isConnected && !dom.hasClass(notification, 'ui-notification--closing') && !dom.hasClass(notification, 'ui-notification--swipe-dismissed');
    const isExpanded = (): boolean => dom.hasClass(notification, 'ui-notification--expanded');
    const isExpandable = (): boolean => dom.hasClass(notification, 'ui-notification--expandable');

    const clearClickSuppression = (): void => {
        suppressNextClick = false;
        if (suppressNextClickTimer) {
            clearTimeout(suppressNextClickTimer);
            suppressNextClickTimer = null;
        }
    };

    const suppressUpcomingClick = (): void => {
        clearClickSuppression();
        suppressNextClick = true;
        suppressNextClickTimer = setTimeout(clearClickSuppression, NOTIFICATION_CLICK_SUPPRESSION_MS);
    };

    const clearPendingSingleClick = (): void => {
        if (pendingSingleClickTimer) {
            clearTimeout(pendingSingleClickTimer);
            pendingSingleClickTimer = null;
        }
    };

    const toggleExpanded = (): void => {
        if (!canInteract()) return;
        refreshToastNotificationInteractivity(notification);
        if (!isExpandable()) {
            return;
        }
        const nextExpanded = !isExpanded();
        animateToastExpansion(notification, nextExpanded);
        syncExpansionButton(notification);
        lifecycle.resumeAutoDismiss();
    };

    const handleClick = (event: MouseEvent): void => {
        if (suppressNextClick) {
            clearPendingSingleClick();
            clearClickSuppression();
            event.preventDefault();
            event.stopPropagation();
            return;
        }
        if (event.button !== 0) {
            clearPendingSingleClick();
            return;
        }
        if (isNotificationControlTarget(event.target)) {
            clearPendingSingleClick();
            return;
        }
        if (hasActiveNotificationTextSelection(notification)) {
            clearPendingSingleClick();
            return;
        }
        if (event.detail === 0) {
            clearPendingSingleClick();
            toggleExpanded();
            return;
        }
        if (event.detail > 1) {
            clearPendingSingleClick();
            return;
        }
        clearPendingSingleClick();
        pendingSingleClickTimer = setTimeout(() => {
            pendingSingleClickTimer = null;
            if (!canInteract()) {
                return;
            }
            toggleExpanded();
        }, NOTIFICATION_DOUBLE_CLICK_DELAY_MS);
    };

    const handleDoubleClick = (event: MouseEvent): void => {
        if (event.button !== 0 || event.detail < 2) {
            return;
        }
        clearPendingSingleClick();
        if (isNotificationControlTarget(event.target)) {
            return;
        }
        event.preventDefault();
        event.stopPropagation();
        const message = resolveNotificationMessage(notification);
        if (message) {
            terminateHandledPromise(copyNotificationMessage(message));
        }
    };

    const expandButton = notification.ownerDocument.createElement('button');
    expandButton.type = 'button';
    expandButton.className = 'ui-notification__expand ui-round-button';
    expandButton.hidden = true;
    dom.setHTML(expandButton, toTrustedUiHtml(renderDropdownChevron(getIconFromStringSync)), { escape: false });
    expandButton.addEventListener('click', (event) => {
        event.stopPropagation();
        clearPendingSingleClick();
        toggleExpanded();
    });
    insertWithPresence(notification, expandButton);
    dom.setAttribute(notification, 'aria-expanded', 'false');
    notification.addEventListener('click', handleClick);
    notification.addEventListener('dblclick', handleDoubleClick);
    bindToastNotificationSwipeDismissal({
        notification,
        lifecycle,
        isExpanded,
        isBlockedTarget: isNotificationControlTarget,
        suppressUpcomingClick
    });
};

export { bindToastNotificationInteractions, refreshToastNotificationInteractivity };
