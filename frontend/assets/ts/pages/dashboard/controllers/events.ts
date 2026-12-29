/* SoAI - Dashboard page controllers events [frontend/assets/ts/pages/dashboard/controllers/events.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireTrimmedDataAttribute } from '@core/dom/attributes.ts';
import { CHAT_ACTION_BROWSE_CONVERSATIONS, CHAT_ACTION_NEW_CONVERSATION, type ChatRouteAction } from '@core/chat/chatRoutes.ts';
import { DASHBOARD_ACTION_CLOCK_MODE_CYCLE, DASHBOARD_ACTION_IMAGE_DELETE, DASHBOARD_ACTION_IMAGE_TOGGLE_FIT, DASHBOARD_ACTION_IMAGE_UPLOAD, DASHBOARD_ACTION_LOGS_SIZE_DECREASE, DASHBOARD_ACTION_LOGS_SIZE_INCREASE, DASHBOARD_ACTION_MEMO_CANCEL, DASHBOARD_ACTION_MEMO_EDIT, DASHBOARD_ACTION_MEMO_SAVE, DASHBOARD_ACTION_QUICK_ACTION_NAVIGATE, DASHBOARD_ACTION_RECENT_CHATS_ALL, DASHBOARD_ACTION_RECENT_CHATS_NEW, DASHBOARD_ACTION_RECENT_CHATS_OPEN, DASHBOARD_ACTION_REQUEST_DISTRIBUTION_SOURCE_TOGGLE, DASHBOARD_ACTION_THROUGHPUT_METRIC_CYCLE, DASHBOARD_ACTION_THROUGHPUT_VIEW_CYCLE, type DashboardActionId } from '@pages/dashboard/actions.ts';

const QUICK_ACTION_PAGE_ATTRIBUTE = 'quick-action-page';
const RECENT_CHAT_CONVERSATION_ATTRIBUTE = 'conversation-id';

type DashboardActionHandler = (actionElement: HTMLElement) => void;

interface DashboardActionHandlers {
    onLogFontChange: (delta: number) => void;
    onImageUploadOpen: () => void;
    onImageDelete: () => void;
    onImageToggleFit: () => void;
    onMemoCancel: () => void;
    onMemoEdit: () => void;
    onMemoSave: () => void;
    onClockModeCycle: () => void;
    onThroughputMetricCycle: () => void;
    onThroughputViewCycle: () => void;
    onRequestDistributionSourceToggle: () => void;
    onQuickActionNavigate: (pageId: string) => void;
    onRecentChatOpen: (conversationId: string) => void;
    onRecentChatAction: (action: ChatRouteAction) => void;
}

const createDashboardActionHandlers = (dependencies: DashboardActionHandlers): Readonly<Record<DashboardActionId, DashboardActionHandler>> => {
    return {
        [DASHBOARD_ACTION_LOGS_SIZE_DECREASE]: (): void => {
            dependencies.onLogFontChange(-0.1);
        },
        [DASHBOARD_ACTION_LOGS_SIZE_INCREASE]: (): void => {
            dependencies.onLogFontChange(0.1);
        },
        [DASHBOARD_ACTION_IMAGE_UPLOAD]: (): void => {
            dependencies.onImageUploadOpen();
        },
        [DASHBOARD_ACTION_IMAGE_DELETE]: (): void => {
            dependencies.onImageDelete();
        },
        [DASHBOARD_ACTION_IMAGE_TOGGLE_FIT]: (): void => {
            dependencies.onImageToggleFit();
        },
        [DASHBOARD_ACTION_MEMO_CANCEL]: (): void => {
            dependencies.onMemoCancel();
        },
        [DASHBOARD_ACTION_MEMO_EDIT]: (): void => {
            dependencies.onMemoEdit();
        },
        [DASHBOARD_ACTION_MEMO_SAVE]: (): void => {
            dependencies.onMemoSave();
        },
        [DASHBOARD_ACTION_CLOCK_MODE_CYCLE]: (): void => {
            dependencies.onClockModeCycle();
        },
        [DASHBOARD_ACTION_THROUGHPUT_METRIC_CYCLE]: (): void => {
            dependencies.onThroughputMetricCycle();
        },
        [DASHBOARD_ACTION_THROUGHPUT_VIEW_CYCLE]: (): void => {
            dependencies.onThroughputViewCycle();
        },
        [DASHBOARD_ACTION_REQUEST_DISTRIBUTION_SOURCE_TOGGLE]: (): void => {
            dependencies.onRequestDistributionSourceToggle();
        },
        [DASHBOARD_ACTION_QUICK_ACTION_NAVIGATE]: (actionElement: HTMLElement): void => {
            dependencies.onQuickActionNavigate(requireTrimmedDataAttribute(actionElement, QUICK_ACTION_PAGE_ATTRIBUTE, 'Dashboard quick action'));
        },
        [DASHBOARD_ACTION_RECENT_CHATS_OPEN]: (actionElement: HTMLElement): void => {
            dependencies.onRecentChatOpen(requireTrimmedDataAttribute(actionElement, RECENT_CHAT_CONVERSATION_ATTRIBUTE, 'Dashboard recent chat'));
        },
        [DASHBOARD_ACTION_RECENT_CHATS_NEW]: (): void => {
            dependencies.onRecentChatAction(CHAT_ACTION_NEW_CONVERSATION);
        },
        [DASHBOARD_ACTION_RECENT_CHATS_ALL]: (): void => {
            dependencies.onRecentChatAction(CHAT_ACTION_BROWSE_CONVERSATIONS);
        }
    };
};

export { createDashboardActionHandlers };
