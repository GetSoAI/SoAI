/* SoAI - Chat conversation view contract [frontend/assets/ts/pages/chat/controllers/chatpage/conversations/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ChatConversationTerminalIndicator } from '@core/chat/protocols.ts';
import type { Conversation, ConversationExecutionStatus } from '@features/chat/public.ts';
import type { ChatConversationActionsContract } from '@pages/chat/controllers/chatconversationactionscontroller/contracts.ts';
import type { PageFeedbackOwnerHost } from '@core/routing/pages/basepagecore/PageFeedback.ts';
import type { ChatConfigurationRuntimeOwner } from '@pages/chat/controllers/chatpage/runtime/ChatConfigurationRuntime.ts';
import type { ChatComposerSurfaceRuntimeOwner } from '@pages/chat/controllers/chatpage/runtime/ChatComposerSurfaceRuntime.ts';
import type { ChatConversationRuntimeOwner } from '@pages/chat/controllers/chatpage/runtime/ChatConversationRuntime.ts';
import type { ChatTurnRuntimeOwner } from '@pages/chat/controllers/chatpage/runtime/ChatTurnRuntime.ts';
import type { ChatConversationStateHost } from '@pages/chat/state/ChatConversationStateManager.ts';
import type { ChatSettingsStateHost } from '@pages/chat/state/ChatSettingsStateManager.ts';
import type { ChatViewStateHost } from '@pages/chat/state/ChatViewStateManager.ts';
import type { ChatRuntimeServicesHost } from '@pages/chat/state/ChatRuntimeServiceManager.ts';
import type { ChatUiTaskScopeHost } from '@pages/chat/controllers/chatpage/runtime/ChatUiTaskScopeManager.ts';
import type { PageServicesOwnerHost } from '@core/routing/pages/basepagecore/PageServices.ts';
import type { PageLifecycleOwnerHost } from '@core/routing/pages/basepage/PageLifecycle.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { SanitizerApi } from '@core/pagecontext/public.ts';
import type { SelectionState } from '@core/selection/state.ts';
import type { ChatModelSessionContract } from '@pages/chat/controllers/chatpage/models/contracts.ts';
import type { ChatPagePresentationContract } from '@pages/chat/controllers/chatpage/presentation/contracts.ts';
import type { ChatPageStorageSource } from '@pages/chat/controllers/chatpage/construction/baseHost.ts';
import type { replaceChatConversationRoute } from '@pages/chat/controllers/navigation/routeSynchronization.ts';

interface ChatConversationViewStatePort extends ChatComposerSurfaceRuntimeOwner, ChatConfigurationRuntimeOwner, ChatConversationRuntimeOwner, ChatTurnRuntimeOwner, ChatConversationStateHost, ChatSettingsStateHost, ChatViewStateHost, ChatRuntimeServicesHost {}

interface ChatConversationViewRuntimePort extends ChatUiTaskScopeHost, PageServicesOwnerHost, PageLifecycleOwnerHost, PageDomOwnerHost, PageFeedbackOwnerHost {}

export interface ChatConversationViewDependencies extends ChatConversationViewStatePort, ChatConversationViewRuntimePort {
    router: Parameters<typeof replaceChatConversationRoute>[0]['router'];
    pageContext: { sanitizer: SanitizerApi };
    modelSession: ChatModelSessionContract;
    presentation: ChatPagePresentationContract;
    conversationSelection: SelectionState;
    aiSetupStorage: Pick<ChatPageStorageSource, 'isAiSetupResumable'>;
}

type ConversationAttentionStatus = 'none' | 'agent_plan_unseen';
type ChatConversationRenderOutcome = 'messages-unchanged' | 'dom-reconciled' | 'not-rendered' | 'superseded';

interface ConversationSidebarStatus {
    executionStatus: ConversationExecutionStatus;
    terminalStatus: ChatConversationTerminalIndicator | null;
    attentionStatus: ConversationAttentionStatus;
    isExecuting: boolean;
    isChatStreaming: boolean;
}

interface SidebarListReadiness {
    isCurrent(): boolean;
}

interface ConversationSidebarStatusSyncOptions {
    scheduleConversationListRender: boolean;
}

interface ChatConversationRenderOptions {
    canCommit?: () => boolean;
    viewportStabilityScope?: 'transaction' | 'caller';
    untilShown?: boolean;
}

interface ChatConversationViewContract {
    initializeActions(actions: ChatConversationActionsContract): void;
    initializeSearch(): void;
    refresh(): Promise<void>;
    refreshListAndHeader(): Promise<void>;
    renderList(): Promise<void>;
    revealInList(conversationId: string): Promise<boolean>;
    syncSidebarListVisibility(visible: boolean): Promise<SidebarListReadiness>;
    renderCurrent(options?: ChatConversationRenderOptions): Promise<void>;
    onRendered(handler: (outcome: ChatConversationRenderOutcome) => void): () => void;
    prepareMessages(conversationId: string): Promise<void>;
    current(): Conversation | null;
    invalidate(scope?: 'current' | 'list' | 'both'): void;
    refreshWorkerRendering(): void;
    invalidateMessagePresentation(): void;
    requireActions(): ChatConversationActionsContract;
    replaceRoute(conversationId: string | null, options?: { signal?: AbortSignal | null }): Promise<void>;
    isStreaming(conversationId: string): boolean;
    resolveSidebarStatus(conversationId: string): ConversationSidebarStatus;
    isExecuting(conversationId: string): boolean;
    syncSidebarStatus(conversationId: string, options: ConversationSidebarStatusSyncOptions): boolean;
    terminalIndicator(conversationId: string): ChatConversationTerminalIndicator | null;
    acknowledgeTerminalAttentionIfViewed(conversationId: string | null, assistantAtMs?: number | null): void;
    refreshActivityClock(): void;
    activeComparisonRun(conversationId: string): { assistantTurnTimestamp: number; variantCount: number } | null;
    reportFailure(error: Error): void;
    openEnsuringLoaded(conversationId: string): void;
    refreshSidebar(): Promise<void>;
    dispose(): void;
    initializeEmptyStateNavigation(container: Element): void;
}

export type { ChatConversationRenderOptions, ChatConversationRenderOutcome, ChatConversationViewContract, ConversationAttentionStatus, ConversationSidebarStatus, ConversationSidebarStatusSyncOptions, SidebarListReadiness };
export interface ChatConversationViewHost {
    conversationView: ChatConversationViewContract;
}
