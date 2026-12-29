/* SoAI - Chat UI manager contracts [frontend/assets/ts/features/chat/chatuimanager/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ConversationInputQueueRead } from '@features/chat/conversationinputs/ConversationInputTypes.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import type { DomPropertyValue } from '@core/dom/propertyValues.ts';
import type { ConversationInputActiveState } from '@core/chat/protocols.ts';
import type { KnowledgeAttachmentSummary } from '@core/api/contracts/webuiAttachmentContracts.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import type { ModalPresenterApi } from '@core/modals/modalPresenter.ts';
import type { SanitizerApi } from '@core/pagecontext/public.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import type { ChatAttachment, ChatContentSegment, ChatMessage, ConversationContract, ToolActivityItem } from '@features/chat/ChatTypes.ts';
import type { InlineActivityDetailsCancelRequest, InlineActivityDetailsRenderRequest } from '@features/chat/message/inlineActivityDetailsIdentity.ts';
import type { MessageReferenceResolver } from '@features/chat/message/messageReferenceResolution.ts';
import type { RagIngestionStatus } from '@features/chat/ingestion/types.ts';
import type { ChatTurnAdmissionSnapshot } from '@features/chat/chatstreamservice/types.ts';
import type { ChatNavigationMemory } from '@features/chat/storage/chatNavigationMemory.ts';
import type { MainTimelineScrollMeasurement } from '@features/chat/mainTimelineScroll.ts';
import type { MessageWindowScrollAnchor } from '@features/chat/chatuimanager/messageWindowScrollAnchor.ts';
import type { Deferred } from '@core/runtime/deferred.ts';

import type { ModalSessionContext } from '@core/modals/modalSession.ts';
import type { AttachmentPreviewEntry } from '@features/chat/chatuimanager/attachmentPreviewReconciler.ts';

export interface DraftPreviewEntry extends AttachmentPreviewEntry {
    addedAtMs: number;
}

export type DraftPreviewModalSession = {
    conversationId: string | null;
    list: HTMLElement;
    closeButton: HTMLElement;
    close: ModalSessionContext<undefined>['close'];
};

type DebouncedHandler = {
    (): void;
    cancel?: () => void;
};

export type ConversationInputPreview = {
    inputId: string;
    inputType: 'prompt' | 'steer';
    state: ConversationInputActiveState | 'regeneration_failed';
    text: string;
    attachmentContent: readonly ChatContentSegment[];
    pendingMediaCount?: number;
    acceptedAtMs?: number;
    isHeld: boolean;
};

export interface ConversationInputModalSession {
    conversationId: string;
    inputId: string;
    modal: HTMLElement;
    body: HTMLElement;
    textElement: HTMLElement;
    attachmentStrip: HTMLElement;
    deleteButton: HTMLButtonElement;
    presenter: ModalPresenterApi;
}

type MessageWindowRequestDirection = 'before' | 'after';

export type AdvancedScrollPreviewElements = {
    messagesArea: HTMLElement;
    messagesRoot: HTMLElement;
    overlay: HTMLElement;
    canvas: HTMLElement;
    viewport: HTMLElement;
    fadeTop: HTMLElement;
    fadeBottom: HTMLElement;
};

export type AdvancedScrollPreviewVisibilityController = {
    sync: (visibleWanted: boolean) => void;
    suspend: () => void;
    resume: () => void;
    isVisible: () => boolean;
    dispose: () => void;
};

export type ChatChromeVisibilityRuntime = {
    observeScroll: () => MainTimelineScrollMeasurement | null;
    sync: () => void;
    reset: () => void;
    revealComposer: () => void;
    dispose: () => void;
};

export type ChatComposerActionMode = 'send' | 'stop' | 'steer' | 'queue' | 'resume';

export type ElementSelectorKey = 'input' | 'actionBtn' | 'attachBtn' | 'messagesArea' | 'preview' | 'toolApprovalPreview' | 'askUserPreview' | 'secretPromptPreview' | 'voiceRecordingPreview';

interface ChatUiCompositionPort {
    applyTextZoom: () => void;
    updateExportButtonVisibility: () => void;
    applyWidescreenMode: () => void;
    applySidebarState: () => void;
}

interface ChatUiSettingsPort {
    isAutoHideChatComposerEnabled: () => boolean;
    isAutoHideChatHeaderEnabled: () => boolean;
}

interface ChatUiSidebarPort {
    getSidebarOpen: () => boolean;
    setSidebarOpen: (open: boolean) => void;
}

type ChatUiNavigationPort = Pick<ChatNavigationMemory, 'getConversationScrollSnapshot' | 'rememberConversationScrollSnapshot' | 'forgetConversationScrollSnapshot' | 'persistConversationScrollSnapshots'>;

interface ChatUiSessionPort {
    privateDraft?(): { readonly signal: AbortSignal; readonly composer: Pick<import('@features/chat/composerdraft/PeopleComposerController.ts').PeopleComposerController, 'files' | 'canSend' | 'hasText'> } | null;
    privateTimeline?(): { readonly thread: { id: string } | null; readonly hasNewer: boolean; get(id: string): { created: number; position: number } | undefined } | null;
    isConversationFindOpen?: () => boolean;
    getCurrentConversationId: () => string | null;
    getCurrentConversation: () => ConversationContract | null;
    getCurrentModel: () => string | null;
    getModelStreamHasPayload: () => boolean;
    isModelAvailable: (modelId: string) => boolean;
    isConversationExecuting: (conversationId: string) => boolean;
    getTurnAdmission: (conversationId: string) => ChatTurnAdmissionSnapshot;
    hasActiveComparisonRun: (conversationId: string) => boolean;
    isThinkingFeatureEnabled: () => boolean;
    hasPendingAttachmentProcessing: () => boolean;
}

interface ChatUiDraftPort {
    getAttachments: () => ChatAttachment[] | null;
    getRagIngestionStatus: () => RagIngestionStatus | null;
    getDraftKnowledgeAttachments: () => readonly KnowledgeAttachmentSummary[] | null;
    refreshDraftKnowledgeAttachments: () => void;
    getQueueRead?: () => ConversationInputQueueRead | null;
    getConversationInputs: () => ConversationInputPreview[] | null;
    hasDispatchingConversationInput: () => boolean;
    saveChatState: (force?: boolean) => void;
    requestMessageWindow: (direction: MessageWindowRequestDirection) => void;
}

interface ChatUiRuntimePort {
    on: (target: EventTarget, event: string, handler: (event: Event) => void, options?: AddEventListenerOptions) => () => void;
    createDebouncedHandler: <TArguments extends (JsonValue | null | undefined)[]>(functionValue: (...inputArguments: TArguments) => void, delay: number) => ((...inputArguments: TArguments) => void) & { cancel?: () => void };
    setTimer: (functionValue: () => void, delay: number) => number;
    clearTimer: (timer: number) => void;
}

interface ChatUiDomPort {
    getDocument: () => Document;
    getData: (element: Element | null, key: string) => string | null;
    setHTML: (element: Element, html: TrustedHtml | string, options?: { escape?: boolean }) => void;
    setStyle: (element: HTMLElement, prop: string, value: string | null) => void;
}

interface ChatUiMessagePort {
    resolveMessageReference: MessageReferenceResolver;
    renderInlineActivityDetailsAsync: (inputArguments: InlineActivityDetailsRenderRequest) => void;
    cancelInlineActivityDetailsRender: (inputArguments: InlineActivityDetailsCancelRequest) => void;
    postRender: (container: Element | null) => void;
    invalidateMessageCache: (message: ChatMessage) => void;
    invalidateMessageProjectionCache: (message: ChatMessage) => void;
    isMessageEditing: () => boolean;
}

export interface ChatUiManagerDependencies {
    readonly owner: PresentationOwner;
    sanitizer: SanitizerApi;
    optionalUI: (selector: string, context?: Element) => Element | null;
    queryUI: (selector: string, context?: Element) => Element[];
    toggleClassName: (element: Element, className: string, add: boolean) => void;
    updateAttribute: (element: Element, attr: string, value: string | null) => void;
    updateProperty: (element: Element, prop: string, value: DomPropertyValue) => void;
    updateHTML: (element: Element, html: TrustedHtml | string) => void;
    getCachedIcon: (name: IconName, options?: IconOptions) => TrustedHtml;
    dom: ChatUiDomPort;
    composition: ChatUiCompositionPort;
    settings: ChatUiSettingsPort;
    sidebar: ChatUiSidebarPort;
    session: ChatUiSessionPort;
    navigation: ChatUiNavigationPort;
    drafts: ChatUiDraftPort;
    runtime: ChatUiRuntimePort;

    messageManager: ChatUiMessagePort;
    hydrateToolImageProjection: (inputArguments: { conversationId: string; callId: string; assistantTurnAtMs: number; modelVariantIndex: number }) => Promise<ToolActivityItem | null>;
    renderCurrentConversation: () => Promise<void>;
}

export interface ChatUIManagerState {
    draftPreviewConversationId: string | null;
    draftAttachmentEntries: readonly DraftPreviewEntry[];
    draftPromptEntries: readonly DraftPreviewEntry[];
    draftPreviewModal: DraftPreviewModalSession | null;
    speechSetupAbortController: AbortController | null;
    speechSetupSelection: ((mimeTypes: readonly string[], persisted?: boolean) => void) | null;
    conversationInputModal: ConversationInputModalSession | null;
    autoScrollEnabled: boolean;
    autoScrollUserIntentActive: boolean;
    autoScrollRevealPendingDeparture: boolean;
    autoScrollIntentDisposers: Array<() => void>;
    elementCache: Partial<Record<ElementSelectorKey, HTMLElement | null>>;
    scrollTimer: number | null;
    olderMessagesRequestTimer: number | null;
    scrollDebounceHandler: DebouncedHandler | null;
    scrollListenerDisposer: (() => void) | null;
    scrollListenerMessagesArea: HTMLElement | null;
    messagesAutoScrollLockDisposer: (() => void) | null;
    messagesAutoScrollLockArea: HTMLElement | null;
    conversationScrollSnapshotPersistTimer: number | null;
    conversationScrollSnapshotPersistenceDisposer: (() => void) | null;
    pendingConversationScrollRestoreConversationId: string | null;
    userStoppedTurn: { conversationId: string; requestId: string | null } | null;
    failedConversationScrollRestoreConversationId: string | null;
    activeConversationScrollRestore: { conversationId: string; generation: number; messagesArea: HTMLElement; renderAnchor: MessageWindowScrollAnchor | 'bottom'; disposers: Array<() => void>; deadlineTimer: number | null; firstMovement: Deferred<void>; settled: Deferred<void>; completion: (cancelled: boolean) => void } | null;
    conversationScrollRestoreGeneration: number;
    attachedFilesPreviewLayoutDisposer: (() => void) | null;
    advancedScrollPreviewDisposer: (() => void) | null;
    advancedScrollPreviewOverlay: HTMLElement | null;
    advancedScrollPreviewVisibilityController: AdvancedScrollPreviewVisibilityController | null;
    activeConversationTransitionId: number | null;
    messagesAreaInsetsDisposer: (() => void) | null;
    generatedImageRecoveryDisposer: (() => void) | null;
    chatChromeVisibilityRuntime: ChatChromeVisibilityRuntime | null;
    modalPresenter: ModalPresenterApi | null;
}

export interface ChatUIManagerContext {
    dependencies: ChatUiManagerDependencies;
    elementSelectors: Record<ElementSelectorKey, string>;
    state: ChatUIManagerState;
}

export type { MessageWindowRequestDirection };
