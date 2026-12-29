/* SoAI - Dashboard page recent chats widget [frontend/assets/ts/pages/dashboard/controllers/dashboardRecentChatsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { reconcilePresenceList } from '@core/animations/presence/public.ts';
import { captureReorderMotion } from '@core/animations/reorderMotion.ts';
import type { WebuiConversationResponse } from '@core/api/contracts/webuiConversationContracts.ts';
import { formatChatDate, renderConversationFavoriteIndicator } from '@core/chat/conversationRowPresentation.ts';
import type { DashboardHost, DashboardTimerControl } from '@core/edition/dashboardContribution.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatLocalizedNumber } from '@core/localization/public.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { WEBSOCKET_EVENT_CONTRACTS } from '@core/realtime/eventcontracts/registry.ts';
import { createWebSocketContractBinding, subscribeManagedWebSocketContracts } from '@core/realtime/websocketBatchSubscription.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { DASHBOARD_ACTION_RECENT_CHATS_ALL, DASHBOARD_ACTION_RECENT_CHATS_OPEN } from '@pages/dashboard/actions.ts';

interface DashboardRecentChatsControllerDependencies {
    host: DashboardHost;
    timers: DashboardTimerControl;
    listConversations: () => Promise<readonly WebuiConversationResponse[]>;
    logDebug: (message: string, detail?: Error) => void;
}

const CONTENT_ID = 'dashboard-recentChats-content';
const VISIBLE_LIMIT = 11;
const REFRESH_DEBOUNCE_MS = 500;
const RELATIVE_TIME_REFRESH_MS = 60_000;

type RecentChat = Pick<WebuiConversationResponse, 'id' | 'title' | 'messageCount' | 'lastModifiedAtMs' | 'isFavorite' | 'color' | 'isArchived'>;
type RecentChatUpdate = (chat: RecentChat | undefined) => RecentChat | null | undefined;

const resolveRowKey = (row: HTMLElement): string | null => row.getAttribute('data-conversation-id') ?? (row.getAttribute('data-action') === DASHBOARD_ACTION_RECENT_CHATS_ALL ? DASHBOARD_ACTION_RECENT_CHATS_ALL : null);

const renderRow = (conversation: RecentChat): TrustedHtml => uiHtml`<button type="button" class="dashboard-recent-chat ui-color-surface u-cursor-pointer u-text-left" data-presence-atomic data-action="${uiAttr(DASHBOARD_ACTION_RECENT_CHATS_OPEN)}" data-conversation-id="${uiAttr(conversation.id)}" aria-label="${uiAttr(conversation.title)}" data-tooltip="${uiAttr(conversation.title)}"${uiAttributes({ 'data-surface-color': conversation.color })}><span class="dashboard-recent-chat-title" dir="auto">${conversation.title}</span>${renderConversationFavoriteIndicator(conversation.isFavorite)}<span class="dashboard-recent-chat-time u-text-tertiary">${formatChatDate(conversation.lastModifiedAtMs)}</span></button>`;

const renderAllRow = (total: number): TrustedHtml => {
    const label = i18n.t('dashboard.sections.recentChats.all');
    return uiHtml`<button type="button" class="dashboard-recent-chat dashboard-recent-chat--all ui-color-surface u-cursor-pointer u-text-left" data-presence-atomic data-action="${uiAttr(DASHBOARD_ACTION_RECENT_CHATS_ALL)}" aria-label="${uiAttr(label)}" data-tooltip="${uiAttr(label)}"><span class="dashboard-recent-chat-title u-text-secondary">${label}</span><span class="dashboard-recent-chat-time u-text-tertiary">${formatLocalizedNumber(total)}</span></button>`;
};

const hasReorderedRows = (content: HTMLElement, conversations: readonly RecentChat[]): boolean => {
    const nextIds = conversations.map((conversation) => conversation.id);
    const next = new Set(nextIds);
    const current = Array.from(content.children, (row) => (row instanceof HTMLElement ? resolveRowKey(row) : null)).filter((key): key is string => key !== null && next.has(key));
    const retained = new Set(current);
    return nextIds.filter((id) => retained.has(id)).some((id, index) => id !== current[index]);
};

class DashboardRecentChatsController {
    readonly #dependencies: DashboardRecentChatsControllerDependencies;
    #catalog: Map<string, RecentChat> | null = null;
    #pending: Array<{ id: string; update: RecentChatUpdate }> = [];
    #loading = false;
    #failed = false;
    #sequence = 0;
    #refreshTimer: number | null = null;
    #clockTimer: number | null = null;
    #unsubscribe: (() => void) | null = null;

    constructor(dependencies: DashboardRecentChatsControllerDependencies) {
        this.#dependencies = dependencies;
    }

    renderSection(): void {
        if (!this.#unsubscribe) {
            this.#unsubscribe = subscribeManagedWebSocketContracts({
                label: 'DashboardRecentChats',
                events: [
                    createWebSocketContractBinding({ contract: WEBSOCKET_EVENT_CONTRACTS.conversation.created, handler: (event) => this.#apply(event.convId, () => ({ id: event.convId, title: event.title, messageCount: 0, lastModifiedAtMs: event.lastModifiedAtMs, isFavorite: event.isFavorite, color: event.color, isArchived: event.isArchived })) }),
                    createWebSocketContractBinding({ contract: WEBSOCKET_EVENT_CONTRACTS.conversation.updated, handler: (event) => this.#apply(event.convId, (chat) => chat && { ...chat, lastModifiedAtMs: event.lastModifiedAtMs, title: event.title ?? chat.title, isFavorite: event.isFavorite ?? chat.isFavorite, color: event.color === undefined ? chat.color : event.color, isArchived: event.isArchived ?? chat.isArchived, messageCount: event.messageCount ?? chat.messageCount }) }),
                    createWebSocketContractBinding({ contract: WEBSOCKET_EVENT_CONTRACTS.conversation.deleted, handler: (event) => this.#apply(event.convId, () => null) }),
                    createWebSocketContractBinding({ contract: WEBSOCKET_EVENT_CONTRACTS.conversation.messageSaved, handler: (event) => this.#apply(event.convId, (chat) => chat && { ...chat, messageCount: event.messageCount, lastModifiedAtMs: event.lastModifiedAtMs }) }),
                    createWebSocketContractBinding({ contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.connected, handler: () => this.#scheduleRefresh() })
                ]
            });
            this.#clockTimer = this.#dependencies.timers.setTimer(() => this.#render(), RELATIVE_TIME_REFRESH_MS, { repeat: true });
            terminateHandledPromise(this.#refresh());
        }
        this.#render();
    }

    destroy(): void {
        this.#unsubscribe?.();
        this.#unsubscribe = null;
        this.#dependencies.timers.clearTimer(this.#refreshTimer);
        this.#dependencies.timers.clearTimer(this.#clockTimer);
        this.#refreshTimer = null;
        this.#clockTimer = null;
        this.#sequence += 1;
        this.#catalog = null;
        this.#pending = [];
        this.#loading = false;
        this.#failed = false;
    }

    #apply(id: string, update: RecentChatUpdate): void {
        if (this.#loading) this.#pending.push({ id, update });
        else if (this.#patch(id, update)) this.#render();
    }

    #patch(id: string, update: RecentChatUpdate): boolean {
        const catalog = this.#catalog;
        const next = catalog ? update(catalog.get(id)) : undefined;
        if (!catalog || next === undefined) {
            this.#scheduleRefresh();
            return false;
        }
        if (next === null) catalog.delete(id);
        else catalog.set(id, next);
        return true;
    }

    #scheduleRefresh(): void {
        if (this.#refreshTimer !== null) return;
        this.#refreshTimer = this.#dependencies.timers.setTimer(() => {
            this.#refreshTimer = null;
            terminateHandledPromise(this.#refresh());
        }, REFRESH_DEBOUNCE_MS);
    }

    async #refresh(): Promise<void> {
        const sequence = ++this.#sequence;
        this.#pending = [];
        this.#loading = true;
        try {
            const conversations = await this.#dependencies.listConversations();
            if (sequence !== this.#sequence) return;
            this.#catalog = new Map(conversations.map(({ id, title, messageCount, lastModifiedAtMs, isFavorite, color, isArchived }) => [id, { id, title, messageCount, lastModifiedAtMs, isFavorite, color, isArchived }]));
            for (const { id, update } of this.#pending) this.#patch(id, update);
            this.#failed = false;
        } catch (error) {
            if (sequence !== this.#sequence) return;
            this.#failed = true;
            this.#dependencies.logDebug('Dashboard recent chats refresh failed', ensureError(error));
        }
        this.#pending = [];
        this.#loading = false;
        this.#render();
    }

    #render(): void {
        const content = this.#dependencies.host.optionalHTMLElement(CONTENT_ID);
        if (!content) return;
        const chats = Array.from(this.#catalog?.values() ?? [])
            .filter((chat) => chat.messageCount > 0 && !chat.isArchived)
            .sort((first, second) => second.lastModifiedAtMs - first.lastModifiedAtMs || second.id.localeCompare(first.id, 'en'));
        const conversations = chats.slice(0, VISIBLE_LIMIT);
        const [stateClass, stateText] = this.#catalog !== null ? ['section-empty', i18n.t('dashboard.sections.recentChats.empty')] : this.#failed ? ['section-empty', i18n.t('common.error')] : ['section-loading', i18n.t('common.loading')];
        const motion = hasReorderedRows(content, conversations) ? captureReorderMotion(content, resolveRowKey) : null;
        reconcilePresenceList({ list: content, rowsHtml: joinUiHtml(chats.length === 0 ? [] : [...conversations.map(renderRow), renderAllRow(chats.length)]), emptyStateHtml: uiHtml`<div class="${uiAttr(stateClass)}" data-presence data-presence-atomic>${stateText}</div>`, resolveRowKey });
        motion?.play(content, false);
    }
}

export { DashboardRecentChatsController };
