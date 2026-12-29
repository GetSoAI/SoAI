/* SoAI - Chat action routing domain contracts [frontend/assets/ts/pages/chat/controllers/actionhandlers/core/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { FileBrowserTaskObserver } from '@core/fileexplorerbrowser/types.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import type { SecretPromptInteractionResolutionRequest } from '@core/api/contracts/webuiChatOperationContracts.ts';
import type { KnowledgeAttachmentSummary } from '@core/api/contracts/webuiAttachmentContracts.ts';
import type { NotificationType } from '@core/ui/notifications/notifications.ts';
import type { ChatActionId, ChatAttachment, ChatPageApi, ChatStreamStopOptions, ChatTurnAdmissionSnapshot, ComposerDraftTransferMode, Conversation, ConversationContract, ConversationWorkspacePathConfig, RagIngestionAttachmentSource, RagIngestionStatus, SoaiPathDraftRecord } from '@features/chat/public.ts';
import type { ComposerSendScope, ConversationInputComposerOutcome, SendMessageOptions } from '@pages/chat/controllers/chatmessagesendingcontroller/types.ts';
import type { PageResources } from '@core/routing/pages/basepagecore/PageResources.ts';
import type { PageFeedback } from '@core/routing/pages/basepagecore/PageFeedback.ts';

type ChatActionHandler = (actionElement: HTMLElement, event: Event) => void;

interface ChatConversationActionsControllerContract {
    createConversation(options?: { transferMode?: ComposerDraftTransferMode }): Promise<Conversation | null>;
    ensureConversationPersisted(conversation: ConversationContract): Promise<void>;
    handleNewConversationClick(actionElement?: HTMLElement | null): void;
    collapseSidebarIfNarrowViewport(): void;
    deleteConversationById(conversationId: string): void;
    archiveConversationById(conversationId: string): void;
    openConversationEnsuringLoaded(conversationId: string): void;
    toggleConversationFavoriteById(conversationId: string, actionElement?: HTMLElement | null): void;
    switchConversationById(conversationId: string): void;
    startConversationRenameById(conversationId: string): Promise<void>;
    startCurrentConversationTitleEdit(): Promise<void>;
    handleConversationTitleSave(): Promise<void>;
    handleConversationTitleCancel(): void;
    handleConversationListTitleSave(): Promise<void>;
    handleConversationListTitleCancel(): void;
    updateConversationColorById(conversationId: string, color: string | null): void;
}

interface ChatSharedActionPort {
    readonly owner: PresentationOwner;
    signal(): AbortSignal | null;
    pageResources: PageResources;
    feedback: PageFeedback;
    api: ChatPageApi;
    awaitListingTask: FileBrowserTaskObserver;
}

interface ChatNavigationActionPort {
    navigate(page: string): void;
    navigateWithQuery(page: string, query: Record<string, string>): void;
}

interface ChatConversationActionPort {
    privateThreadId(): string | null;
    submitPrivate(): void;
    actions: ChatConversationActionsControllerContract;
    current(): Conversation | null;
    currentId(): string | null;
    export(conversationId: string | null): void;
    captureWorkspaceUpdate(conversationId: string): () => boolean;
    updateWorkspacePath(conversationId: string, config: ConversationWorkspacePathConfig): void;
    isStreaming(conversationId: string): boolean;
    isExecuting(conversationId: string): boolean;
    requireId(actionElement: HTMLElement, ancestorSelector: string | null): string;
    openEnsuringLoaded(conversationId: string): void;
    refreshSidebar(): Promise<void>;
    reportFailure(error: Error): void;
}

interface ChatExecutionActionPort {
    canQueue(conversationId: string): boolean;
    admission(conversationId: string): ChatTurnAdmissionSnapshot;
    syncAdmission(conversationId: string): Promise<ChatTurnAdmissionSnapshot>;
    stop(options?: ChatStreamStopOptions): void;
    run(operationId: string, task: () => Promise<void> | void): void;
    boundary<T>(name: string, functionValue: () => Promise<T>): Promise<T>;
    send(options?: SendMessageOptions): Promise<ConversationInputComposerOutcome>;
    loadOlderInputFailures?(conversationId: string): Promise<void>;
    captureComposerSendScope(conversationId: string | null): ComposerSendScope;
    steer(options?: SendMessageOptions): Promise<ConversationInputComposerOutcome>;
    queue(intent: 'queued' | 'steer', options?: SendMessageOptions): Promise<ConversationInputComposerOutcome>;
}

interface ChatComposerActionPort {
    cycleTokenCounter(): void;
    requireInput(): HTMLTextAreaElement;
    setInput(input: HTMLTextAreaElement, value: string): void;
    openConversationInput(conversationId: string, inputId: string): Promise<void>;
    canRemoveConversationInput(conversationId: string, inputId: string): boolean;
    cancelConversationInput(conversationId: string, inputId: string): Promise<void>;
    resumeConversationInputs(conversationId: string): Promise<void>;
    retryConversationRegeneration(conversationId: string, inputId: string): Promise<void>;
    resolveAskUser(conversationId: string, taskId: string, action: 'submit' | 'cancel'): Promise<void>;
    resolveSecret(conversationId: string, taskId: string, request: SecretPromptInteractionResolutionRequest): Promise<void>;
    resolveToolApproval(conversationId: string, taskId: string, action: 'approve' | 'deny'): Promise<void>;
    toggleCall(): void;
    toggleTools(): Promise<void>;
    openCharacterMap(): void;
    updateInputState(): void;
    applyInputActionVisibility(): void;
    updateInputQueuePreview(): void;
    resolvePrimaryActionMode(): import('@features/chat/public.ts').ChatComposerActionMode;
    canStopHandoff(): boolean;
    noteUserStop(conversationId: string, requestId: string | null): void;
}

interface ChatAttachDraftCounts {
    upload: number;
    camera: number;
    browse: number;
    soaiLink: number;
    knowledge: number;
}

type ChatAttachDraftRemovalSource = keyof ChatAttachDraftCounts;

interface ChatAttachmentActionPort {
    reviewDraftItems(): Promise<void>;
    openDialog(options?: import('@features/attachmodal/public.ts').AttachModalOpenOptions): void;
    captureIntake(): import('@features/chat/public.ts').ChatAttachmentIntake;
    fileUploadEnabled(): boolean;
    cameraEnabled(): boolean;
    sketchEnabled(): boolean;
    drafts(): readonly ChatAttachment[];
    draftCounts(): ChatAttachDraftCounts;
    subscribeDrafts(handler: () => void): () => void;
    requireFileInput(): HTMLInputElement;
    requireFolderInput(): HTMLInputElement;
    uploadFiles(files: File[], intake?: import('@features/chat/public.ts').ChatAttachmentIntake): Promise<void>;
    uploadFolder(files: File[], intake?: import('@features/chat/public.ts').ChatAttachmentIntake): Promise<void>;
    captureCamera(file: File, intake: import('@features/chat/public.ts').ChatAttachmentIntake): Promise<void>;
    uploadSketch(file: File, intake: import('@features/chat/public.ts').ChatAttachmentIntake): Promise<void>;
    addSoaiPaths(records: readonly SoaiPathDraftRecord[], source: 'browse' | 'soaiLink'): number;
    removeFile(fileId: string): Promise<void>;
    removeKnowledge(knowledgeAttachmentId: string): Promise<void>;
    removeAll(source: ChatAttachDraftRemovalSource): Promise<void>;
}

interface ChatAudioActionPort {
    toggleRecording(): void;
    cancelRecording(): void;
}

interface ChatConfigurationActionPort {
    modelDetailId(): string | null;
    toggle(): void;
    openTab(tabId: string): void;
    openMemoryProfile(): void;
    memoryAction(element: HTMLElement): void;
    handleModelAction(actionElement: HTMLElement): void;
    resetPresets(): void;
    newPreset(): void;
    applyPreset(actionElement: HTMLElement): void;
    replacePreset(actionElement: HTMLElement): void;
    renamePreset(actionElement: HTMLElement): void;
    removePreset(actionElement: HTMLElement): void;
    submitPresetEditor(): void;
    cancelPresetEditor(): void;
    reviewPresetEditor(): void;
    restoreDefaults(): Promise<void> | void;
    save(): void;
    openToolOutput(inputArguments: { conversationId: string; callId: string; assistantTurnTimestamp: number; modelVariantIndex: number }): Promise<void>;
}

type InlineMediaLocalFolderTarget = HTMLElement | { folderPath: string; displayPath: string; isCurrent: () => boolean };

interface ChatPresentationActionPort {
    find(action: ChatActionId): void;
    toggleFavoritesAtTop(): void;
    toggleSidebar(): void;
    actionData(actionElement: HTMLElement, key: string): string | null;
    showColorPicker(actionElement: HTMLElement, conversationId: string): void;
    activeColorPickerConversationId(): string | null;
    hideColorPicker(): void;
    hasClipboardSupport(): boolean;
    copyToClipboard(text: string, options?: { notify?: (message: string, type: NotificationType) => void }): Promise<void>;
    copyCodeBlock(actionElement: HTMLElement): Promise<void>;
    copyInlineMediaReference(actionElement: HTMLElement): Promise<void>;
    openInlineMediaLocalFolder(target: InlineMediaLocalFolderTarget): Promise<void>;
    dispatchMessageAction(actionElement: HTMLElement, action: ChatActionId, event: Event): void;
    handleComparisonNavigation(actionElement: HTMLElement): void;
    handleModelControlAction(actionElement: HTMLElement): void;
    uploadAssistantAvatar(): void;
    removeAssistantAvatar(): void;
    uploadUserAvatar(): void;
    removeUserAvatar(): void;
    toggleToolActivityItem(actionElement: HTMLElement): void;
}

interface ChatAgentActionPort {
    cycleMode(): void;
    compact(): void;
    togglePlanBar(): void;
    viewPlan(): void;
    executePlan(): Promise<void>;
}

interface ChatToolbarActionPort {
    toggle(): void;
    enterSelectMode(): void;
    exitSelectMode(): void;
    deleteSelected(): Promise<void>;
    cloneSelected(): Promise<void>;
    cloneConversation(conversationId: string): Promise<void>;
    selectConversation(conversationId: string): void;
    archiveSelected(): Promise<void>;
    openArchived(): void;
    openPrompts(): void;
    selectionActive(): boolean;
    isConversationSelected(conversationId: string): boolean;
    toggleSelection(conversationId: string): void;
}

interface ChatRagActionPort {
    cancel(): Promise<void>;
    status(conversationId: string): RagIngestionStatus | null;
    subscribe(handler: () => void): () => void;
    start(inputArguments: { conversationId: string; conversation: Conversation; files: File[]; attachmentSource: RagIngestionAttachmentSource }): Promise<void>;
    handleKnowledgeChanged(summary: KnowledgeAttachmentSummary): void;
}

interface ChatActionHandlersHost {
    shared: ChatSharedActionPort;
    navigation: ChatNavigationActionPort;
    conversation: ChatConversationActionPort;
    execution: ChatExecutionActionPort;
    composer: ChatComposerActionPort;
    attachments: ChatAttachmentActionPort;
    audio: ChatAudioActionPort;
    configuration: ChatConfigurationActionPort;
    presentation: ChatPresentationActionPort;
    agent: ChatAgentActionPort;
    toolbar: ChatToolbarActionPort;
    rag: ChatRagActionPort;
}

export type { InlineMediaLocalFolderTarget, ChatActionHandler, ChatActionHandlersHost, ChatAgentActionPort, ChatAttachDraftCounts, ChatAttachDraftRemovalSource, ChatAttachmentActionPort, ChatAudioActionPort, ChatComposerActionPort, ChatConfigurationActionPort, ChatConversationActionPort, ChatConversationActionsControllerContract, ChatExecutionActionPort, ChatNavigationActionPort, ChatPresentationActionPort, ChatRagActionPort, ChatSharedActionPort, ChatToolbarActionPort };
