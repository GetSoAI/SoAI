/* SoAI - Shared notifications attention intent [frontend/assets/ts/core/notifications/attentionIntent.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

type NotificationAttentionIntent = {
    conversationId: string;
    notificationId: string;
};

let activeIntent: { key: string; isCurrent: () => boolean } | null = null;

const buildIntentKey = (intent: NotificationAttentionIntent): string | null => {
    const conversationId = intent.conversationId.trim();
    const notificationId = intent.notificationId.trim();
    if (!conversationId || !notificationId) {
        return null;
    }
    return `${conversationId}\u0000${notificationId}`;
};

const setNotificationAttentionIntent = (intent: NotificationAttentionIntent, isCurrent: () => boolean): (() => void) => {
    const key = buildIntentKey(intent);
    if (!key) throw new Error('Notification attention requires conversation and notification identifiers');
    const entry = { key, isCurrent };
    activeIntent = entry;
    return () => {
        if (activeIntent === entry) activeIntent = null;
    };
};

const consumeNotificationAttentionIntent = (intent: NotificationAttentionIntent): boolean => {
    const key = buildIntentKey(intent);
    const current = activeIntent;
    if (current?.key !== key) return false;
    activeIntent = null;
    return current.isCurrent();
};

export { consumeNotificationAttentionIntent, setNotificationAttentionIntent };
