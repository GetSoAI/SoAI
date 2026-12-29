/* SoAI - Conversation row presentation shared by chat lists and the dashboard [frontend/assets/ts/core/chat/conversationRowPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { serverEpochMs } from '@core/time/clock.ts';

const renderConversationFavoriteIndicator = (visible: boolean): TrustedHtml => uiHtml`<span class="conversation-favorite-indicator" data-presence data-presence-atomic aria-hidden="true"${uiAttributes({ hidden: !visible })}>★</span>`;

const formatChatDate = (timestamp: number): string => {
    const diffMins = (serverEpochMs() - timestamp) / 60000;
    if (diffMins < 1) return i18n.t('chat.time.justNow');
    if (diffMins < 60) return i18n.t('chat.time.minutesAgo', { minutes: Math.floor(diffMins) });
    const diffHours = diffMins / 60;
    if (diffHours < 24) return i18n.t('chat.time.hoursAgo', { hours: Math.floor(diffHours) });
    const diffDays = diffHours / 24;
    if (diffDays < 7) return i18n.t('chat.time.daysAgo', { days: Math.floor(diffDays) });
    return i18n.formatDate(new Date(timestamp), { year: 'numeric', month: 'short', day: 'numeric' });
};

export { formatChatDate, renderConversationFavoriteIndicator };
