/* SoAI - Chat message sending controller contracts [frontend/assets/ts/pages/chat/controllers/chatmessagesendingcontroller/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StreamTaskRuntimeContract } from '@core/realtime/streammanager/actions/contracts.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import type { KnowledgeAttachmentSummary } from '@core/api/contracts/webuiAttachmentContracts.ts';
import type { ConversationInputAdmission } from '@core/api/contracts/chatQueueDraftContracts.ts';
import type { ConversationExecutionRunResult } from '@core/chat/protocols.ts';
import type { ConversationModelSettingsUpdate } from '@core/chat/executionSettingsTypes.ts';
import type { ChatAttachment, ChatContentSegment, ChatPageApi, ChatParameters, ChatStreamLifecycle, ChatStreamResponseOptions, ChatStreamStopOptions, ChatTurnAdmissionSnapshot, Conversation, ConversationExportModelDescriptor, ConversationInputEnqueuePayload, LoadConversationMessagesOptions, RagIngestionAttachmentSource, RagIngestionStatus, SoaiPathDraftRecord } from '@features/chat/public.ts';
import type { ComposerSoaiLinkResolutionManager } from '@pages/chat/controllers/chatmessagesendingcontroller/composerSoaiLinkResolutionManager.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { PageResourcesOwnerHost } from '@core/routing/pages/basepagecore/PageResources.ts';
import type { PageFeedbackOwnerHost } from '@core/routing/pages/basepagecore/PageFeedback.ts';

import type { ConversationActivationSnapshot } from '@pages/chat/controllers/page/concurrency/ChatConcurrencyController.ts';

type QueuedSendBlockReason = 'aborted' | 'conversation-mismatch' | 'stale' | 'streaming';

type QueuedSendGuardResult = boolean | { allowed: false; reason: QueuedSendBlockReason };

type QueuedSendGuard = (context: QueuedSendGuardContext) => QueuedSendGuardResult;

type QueuedSendOutcome = { status: 'sent' } | { status: 'aborted' } | { status: 'blocked'; reason: QueuedSendBlockReason };
type ConversationInputComposerOutcome = 'enqueued' | 'empty' | 'not-admitted' | 'stale' | 'conversation-changed';
interface ComposerSendScope {
    isCurrent(adoptedConversationId?: string): boolean;
    isDraftCurrent(adoptedConversationId?: string): boolean;
    captureDraftGuard(): () => boolean;
}

interface SendMessageOptions {
    steeringTargetRequestId?: string | null;
    composerScope?: ComposerSendScope | undefined;
    onEffectiveSendCommitted?: (() => void) | undefined;
}

interface QueueConversationInputOptions extends SendMessageOptions {
    signal?: AbortSignal;
    beforeSend?: QueuedSendGuard;
    onAdmissionStarted?: () => void;
}

interface StartRagIngestionArguments {
    conversationId: string;
    conversation: Conversation;
    files: File[];
    attachmentSource: RagIngestionAttachmentSource;
}

interface ChatRagAttachmentPort {
    currentStatus: () => RagIngestionStatus | null;
    statusForConversation: (conversationId: string) => RagIngestionStatus | null;
    currentKnowledgeDrafts: () => KnowledgeAttachmentSummary[];
    refreshKnowledgeDrafts: () => void;
    handleKnowledgeChanged: (summary: KnowledgeAttachmentSummary) => void;
    subscribeStatus: (handler: () => void) => () => void;
    cancelCurrent: () => Promise<void>;
    cancel: (conversationId: string) => Promise<void>;
    start: (inputArguments: StartRagIngestionArguments) => Promise<void>;
}

interface ChatMessageSendingPort {
    readonly rag: ChatRagAttachmentPort;
    hasPendingAttachmentProcessing: () => boolean;
    sendMessage: (options?: SendMessageOptions) => Promise<ConversationInputComposerOutcome>;
    sendTextMessage: (text: string, attachmentContent?: readonly ChatContentSegment[]) => Promise<void>;
    sendQueuedTextMessage: (text: string, attachmentContent: readonly ChatContentSegment[], signal: AbortSignal, beforeSend: (context: QueuedSendGuardContext) => QueuedSendGuardResult) => Promise<QueuedSendOutcome>;
    resolveSoaiLinksFromInput: (input: HTMLTextAreaElement, inputValue: string) => Promise<void>;
    runConversationExecutionIfIdle: (conversationId: string, task: () => Promise<void>) => Promise<ConversationExecutionRunResult>;
    queueConversationInputFromComposer: (intent: 'queued' | 'steer', options?: QueueConversationInputOptions) => Promise<ConversationInputComposerOutcome>;
    steerActiveStream: (options?: SendMessageOptions) => Promise<ConversationInputComposerOutcome>;
    removeAttachedFile: (fileId: string) => Promise<void>;
    removeDraftKnowledgeAttachment: (knowledgeAttachmentId: string) => Promise<void>;
    exportConversation: (conversationId: string | null, selected?: readonly string[]) => void;
    handleFileUpload: (event: Event) => Promise<void>;
    handleSelectedUploadFiles: (files: File[], intake?: import('@features/chat/public.ts').ChatAttachmentIntake) => Promise<void>;
    handleCameraCaptureFile: (file: File, intake?: import('@features/chat/public.ts').ChatAttachmentIntake) => Promise<void>;
    handleFolderUpload: (event: Event) => Promise<void>;
    handleSelectedFolderUploadFiles: (files: File[], intake?: import('@features/chat/public.ts').ChatAttachmentIntake) => Promise<void>;
    dispose: () => void;
}

interface AttachmentManager {
    captureIntake(): import('@features/chat/public.ts').ChatAttachmentIntake;
    hasPendingAttachmentProcessing: () => boolean;
    getAttachments: () => ChatAttachment[];
    getDraftRevision: () => number;
    markDraftCommitStarted: () => void;
    subscribeDraftChanges: (listener: () => void) => () => void;
    markKnowledgeAttachmentChanged: () => void;
    waitForAttachments: (attachments?: readonly ChatAttachment[]) => Promise<void>;
    buildContentFragmentsFromAttachments: (attachments: ChatAttachment[]) => ChatContentSegment[];
    addResolvedSoaiPathRecords: (records: readonly SoaiPathDraftRecord[]) => number;
    discardSoaiPathDraftAttachments: (materializeRecord: (record: SoaiPathDraftRecord) => void) => number;
    checkoutAttachments: (attachments?: readonly ChatAttachment[]) => ChatAttachment[];
    restoreAttachments: (attachments: ChatAttachment[]) => void | Promise<void>;
    handleUpload: (files: File[], inputArguments: { source: 'picker' | 'camera' | 'folder'; visionSupported: boolean; intake?: import('@features/chat/public.ts').ChatAttachmentIntake }) => Promise<void>;
    removeAttachedFile: (fileId: string, materializeRecord: (record: SoaiPathDraftRecord) => void) => Promise<void>;
}

interface StorageManager {
    saveState: (force?: boolean) => void;
    saveChatState: (force?: boolean) => void;
    loadConversationMessages: (conversationId: string, options?: LoadConversationMessagesOptions) => Promise<void>;
    readConversationSnapshot: (conversationId: string, signal?: AbortSignal) => Promise<Conversation>;
    saveAndSync: (conversation: Conversation | null, options?: { force?: boolean; sync?: boolean; messageSyncMode?: 'replace' | 'append_tail' }) => Promise<void>;
    resolveUserKey: () => string | null;
}

interface ChatStreamingController {
    isStreamingConversation: (conversationId: string) => boolean;
    canQueueConversationInput: (conversationId: string) => boolean;
    getStreamLifecycle: (conversationId: string) => ChatStreamLifecycle;
    streamResponse: (conversation: Conversation, options?: ChatStreamResponseOptions) => Promise<void>;
    stopStreaming: (options?: ChatStreamStopOptions) => void;
    interruptStreaming: (conversationId: string, reason?: string) => void;
    waitForConversationIdle: (conversationId: string, signal: AbortSignal) => Promise<void>;
    waitForTerminalReconciliation: (conversationId: string, signal?: AbortSignal | null) => Promise<void>;
    resolveSyncedTurnAdmission: (conversationId: string, signal?: AbortSignal | null) => Promise<ChatTurnAdmissionSnapshot>;
}

interface ConversationManager {
    isConversationPersisted: (conversationId: string) => boolean;
    ensureConversationPersisted: (conversation: Conversation) => Promise<void>;
    updateConversationSettings: (conversationId: string, patch: ConversationModelSettingsUpdate) => Promise<void>;
    updateConversationTitle: (conversationId: string, title: string) => Promise<void>;
}

type AcceptedConversationInput = Pick<ConversationInputAdmission, 'inputId' | 'inputType' | 'acceptedAtMs' | 'isDispatchableHead'> & { settleDraft?: () => void };

interface ConversationInputsManager {
    enqueue: (conversationId: string, payload: ConversationInputEnqueuePayload, conversation: Conversation) => Promise<AcceptedConversationInput>;
}

interface QueuedSendGuardContext {
    conversationId: string;
    startedFromEmptyConversation: boolean;
    createdConversationForSend: boolean;
    isFirstMessage: boolean;
    isStreaming: boolean;
}

interface MessageSendingPlatformPort extends PageDomOwnerHost, PageResourcesOwnerHost, PageFeedbackOwnerHost {
    runWithBoundary: <T>(name: string, functionValue: () => Promise<T>) => Promise<T>;
    handleError: (error: Error, title: string, options?: { notify?: boolean }) => void;
    getDocument: () => Document;
    ensureManagersInitialized: (owner: ChatMessageSendingPort) => Promise<void>;
    ensureConversationForSend: () => Promise<{ conversationId: string; created: boolean } | null>;
    getRuntimeAbortSignal: () => AbortSignal | null;
    subscribeKnowledgeAttachmentChanged: (listener: (summary: KnowledgeAttachmentSummary) => void) => () => void;
}

interface MessageSendingComposerPort {
    getChatInput: () => HTMLTextAreaElement | null;
    queryDocumentUI: (selector: string) => Element[];
    setUIValue: (element: Element, value: string, options?: { attribute?: string }) => void;
    resizeChatInput: (element: Element) => void;
    noteChatInputDraftChanged: (value: string) => void;
    prepareDraftSubmission: () => Promise<NonNullable<ConversationInputEnqueuePayload['draftSubmission']>>;
    settleEmptyDraft: () => Promise<boolean>;
    updateInputState: () => void;
}

interface MessageSendingPresentationPort {
    updateEmptyStateInputHint: () => void;
    refreshConversationsUI: () => Promise<void>;
    invalidateChatMarkup: (scope: 'current' | 'list' | 'both') => void;
    renderCurrentConversation: () => Promise<void>;
    flushDOMUpdates: () => void;
    renderAttachedFilesPreview: () => void;
    updateExportButtonVisibility: () => void;
    shouldAutoScrollAfterContentUpdate: () => boolean;
    forceTimelineScrollToBottom: (behavior?: ScrollBehavior) => void;
}

interface MessageSendingConversationPort {
    captureConversationActivation: () => ConversationActivationSnapshot;
    isConversationActivationCurrent: (activation: ConversationActivationSnapshot, conversationId: string) => boolean;
    getCurrentConversation: () => Conversation | null;
    getConversationById: (conversationId: string) => Conversation | null;
    isConversationExecuting: (conversationId: string) => boolean;
    commitPendingDeletesForConversation: (conversation: Conversation | string) => Promise<void>;
    conversations: Map<string, Conversation>;
    resolveAgentModeForConversation: (conversationId: string) => 'chat' | 'plan' | 'execute';
    waitForPendingAgentModeUpdate: () => Promise<void>;
}

interface MessageSendingModelPort {
    getCurrentModel: () => string | null;
    resolveModelDescriptor: (modelId: string) => ConversationExportModelDescriptor | null;
    isVisionSupportedForCurrentModel: () => boolean;
    getModelStreamHasPayload: () => boolean;
    isModelAvailable: (modelId: string) => boolean;
    getParameters: () => ChatParameters;
}

interface MessageSendingServicePort {
    getSoaiLinkResolutionManager: () => ComposerSoaiLinkResolutionManager;
    getAttachmentManager: () => AttachmentManager;
    getStorageManager: () => StorageManager;
    getChatStreamingController: () => ChatStreamingController;
    getConversationManager: () => ConversationManager;
    getConversationInputsManager: () => ConversationInputsManager;
    getChatApi: () => ChatPageApi;
    trackAcceptedTask: StreamTaskRuntimeContract['trackAcceptedTask'];
    getChatPreferences: () => JsonValue;
    renderConversationExportMessages: (conversation: Conversation) => string;
    enhanceConversationExportInlineMedia: (container: HTMLElement, conversationId: string) => Promise<void>;
}

interface MessageSendingHost {
    platform: MessageSendingPlatformPort;
    composer: MessageSendingComposerPort;
    presentation: MessageSendingPresentationPort;
    conversation: MessageSendingConversationPort;
    model: MessageSendingModelPort;
    services: MessageSendingServicePort;
}

export type { AcceptedConversationInput, AttachmentManager, ConversationInputsManager, StorageManager, ChatMessageSendingPort, ChatRagAttachmentPort, ChatStreamingController, ConversationManager, MessageSendingHost, ConversationInputComposerOutcome, QueueConversationInputOptions, QueuedSendBlockReason, QueuedSendGuard, QueuedSendGuardContext, QueuedSendGuardResult, QueuedSendOutcome, SendMessageOptions, ComposerSendScope, StartRagIngestionArguments, ChatParameters, ChatPageApi, Conversation };
