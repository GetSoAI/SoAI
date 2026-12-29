/* SoAI - Chat page initializers service [frontend/assets/ts/pages/chat/controllers/chatpage/construction/initializers/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireTaskOperationsApi } from '@core/tasks/serviceAccess.ts';
import { createDirectoryListingTaskObserver } from '@core/fileexplorerbrowser/directoryListingTask.ts';
import { buildWebuiConversationSoaiPathThumbnailPath } from '@core/api/endpoints/webuiConversationPaths.ts';
import { getAuthManager } from '@core/auth/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { WEBSOCKET_EVENT_CONTRACTS } from '@core/realtime/eventcontracts/registry.ts';
import { subscribeManagedWebSocketContract } from '@core/realtime/websocketBatchSubscription.ts';
import { isPlainObject } from '@core/typeGuards.ts';
import { ChatAttachmentTransfers, ChatAttachmentManager, ChatAttachmentProcessor, ChatAudioManager, ChatConversationSettingsManager, ChatTtsManager, ChatUIManager, cloneSoaiPathDraftRecordContentPart, type ConversationInputPreview, type ConversationSettingsHost, type SoaiPathDraftRecord } from '@features/chat/public.ts';
import { bindWorkspaceRefresh } from '@pages/chat/controllers/chatpage/construction/initializers/workspaceRefreshController.ts';
import { captureChatAttachmentIntake } from '@pages/chat/controllers/chatpage/construction/initializers/attachmentIntakeController.ts';
import type { ChatControllerInitializationContext, Logger } from '@pages/chat/controllers/chatpage/construction/initializers/contracts.ts';
import { requestConversationMessageWindow } from '@pages/chat/controllers/chatpage/construction/initializers/messageWindowPagingController.ts';
import type { MessageWindowIntent } from '@pages/chat/controllers/page/concurrency/ChatConcurrencyController.ts';
import { isThinkingFeatureEnabled } from '@pages/chat/controllers/page/state.ts';
import { applyWidescreenMode } from '@pages/chat/controllers/chatUiBehaviors.ts';
import { resolveVoiceSttSettings } from '@pages/chat/controllers/voice/service.ts';

const initializeUIManager = (page: ChatControllerInitializationContext): void => {
    if (page.runtime.composerSurface.hasUi()) {
        return;
    }
    const modelAvailability = page.state.conversationState.modelAvailability;
    if (!modelAvailability) {
        throw new Error('ChatPage requires model availability state');
    }
    const pendingMessageWindowRequests = new Map<string, MessageWindowIntent>();
    page.runtime.composerSurface.initializeUi(
        new ChatUIManager({
            owner: page.page.services.mountScope,
            sanitizer: page.platform.pageContext.sanitizer,
            optionalUI: (selector, context) => page.page.pageDom.optional(selector, context),
            queryUI: (selector, context) => page.page.pageDom.query(selector, context),
            toggleClassName: (element, className, add) => page.page.pageDom.toggleClass(element, className, add),
            updateAttribute: (element, attr, value) => page.page.pageDom.updateAttribute(element, attr, value),
            updateProperty: (element, prop, value) => page.page.pageDom.updateProperty(element, prop, value),
            updateHTML: (element, html, options?: { escape?: boolean }) => page.page.pageDom.updateHtml(element, html, options),
            getCachedIcon: (name, options) => page.sessions.presentation.cachedIcon(name, options),
            dom: {
                getDocument: () => page.platform.dom.getDocument(),
                getData: (element, key) => page.platform.dom.getData(element, key),
                setHTML: (element, html, options) => page.platform.dom.setHTML(element, html, options),
                setStyle: (element, prop, value) => page.platform.dom.setStyle(element, prop, value)
            },
            composition: {
                applyTextZoom: () => page.state.settings.applyTextZoom(),
                updateExportButtonVisibility: () => page.sessions.presentation.updateExportButtonVisibility(),
                applyWidescreenMode: () => applyWidescreenMode(page.sessions.uiBehaviors),
                applySidebarState: () => page.sessions.uiBehaviors.layout.applySidebarState()
            },
            settings: {
                isAutoHideChatComposerEnabled: () => page.state.settings.parameters.autoHideChatComposer,
                isAutoHideChatHeaderEnabled: () => page.state.settings.parameters.autoHideChatHeader
            },
            sidebar: {
                getSidebarOpen: () => page.state.viewState.sidebarOpen,
                setSidebarOpen: (open) => {
                    page.state.viewState.sidebarOpen = open;
                }
            },
            session: {
                isConversationFindOpen: () => page.state.viewState.conversationFindOpen,
                privateDraft: () => page.state.conversationState.peopleSession,
                privateTimeline: () => page.state.conversationState.peopleSession?.transcript ?? null,
                getCurrentConversationId: () => page.state.conversationState.currentConversationId,
                getCurrentConversation: () => page.sessions.conversationView.current(),
                getCurrentModel: () => page.state.conversationState.currentModel,
                getModelStreamHasPayload: () => modelAvailability.getModelStreamHasPayload(),
                isModelAvailable: (modelId) => modelAvailability.isModelAvailable(modelId),
                isConversationExecuting: (conversationId) => page.sessions.conversationView.isExecuting(conversationId),
                getTurnAdmission: (conversationId) => page.runtime.turnRuntime.requireStreaming().getCachedTurnAdmission(conversationId),
                hasActiveComparisonRun: (conversationId) => page.runtime.turnRuntime.requireStreaming().hasActiveComparisonRun(conversationId),
                isThinkingFeatureEnabled,
                hasPendingAttachmentProcessing: () => page.sessions.messageSending.hasPendingAttachmentProcessing()
            },
            navigation: page.state.settings.navigationMemory,
            messageManager: page.runtime.conversationRuntime.requireMessages(),
            hydrateToolImageProjection: (inputArguments) => page.platform.toolImages.hydrate(inputArguments),
            renderCurrentConversation: () => page.sessions.conversationView.renderCurrent({ untilShown: true }),
            drafts: {
                getAttachments: () => {
                    const manager = page.runtime.composerSurface.optionalAttachments();
                    return manager ? manager.getAttachments() : null;
                },
                getRagIngestionStatus: () => page.sessions.messageSending.rag.currentStatus(),
                getDraftKnowledgeAttachments: () => page.sessions.messageSending.rag.currentKnowledgeDrafts(),
                refreshDraftKnowledgeAttachments: () => page.sessions.messageSending.rag.refreshKnowledgeDrafts(),
                hasDispatchingConversationInput: () => {
                    const conversationId = page.state.conversationState.currentConversationId;
                    const manager = page.runtime.turnRuntime.optionalConversationInputs();
                    return conversationId !== null && manager !== null && manager.hasDispatchingInput(conversationId);
                },
                getQueueRead: () => {
                    const conversationId = page.state.conversationState.currentConversationId;
                    return conversationId === null ? null : (page.runtime.turnRuntime.optionalConversationInputs()?.getQueueRead(conversationId) ?? null);
                },
                getConversationInputs: () => {
                    const conversationId = page.state.conversationState.currentConversationId;
                    if (!conversationId) {
                        return null;
                    }
                    const manager = page.runtime.turnRuntime.optionalConversationInputs();
                    if (!manager) {
                        return null;
                    }
                    const prompts = manager.getQueuedPrompts(conversationId);
                    const previews: ConversationInputPreview[] = prompts.map((prompt) => ({
                        inputId: prompt.inputId,
                        acceptedAtMs: prompt.acceptedAtMs,
                        inputType: prompt.inputType === 'steer' ? 'steer' : 'prompt',
                        state: prompt.state,
                        text: prompt.text,
                        attachmentContent: prompt.attachmentContent,
                        ...(prompt.pendingMediaCount === undefined ? {} : { pendingMediaCount: prompt.pendingMediaCount }),
                        isHeld: prompt.isHeld
                    }));
                    const retryable = manager.getRetryableRegeneration(conversationId);
                    if (retryable) {
                        previews.push({
                            inputId: retryable.inputId,
                            acceptedAtMs: retryable.acceptedAtMs,
                            inputType: 'prompt',
                            state: 'regeneration_failed',
                            text: i18n.t('pageOutlet.retry'),
                            attachmentContent: [],
                            isHeld: false
                        });
                    }
                    return previews;
                },
                saveChatState: (force: boolean | undefined) => page.runtime.conversationRuntime.requireStorage().saveChatState(force),
                requestMessageWindow: (direction) => {
                    const session = page.state.conversationState.peopleSession;
                    if (session) session.requestWindow(direction);
                    else requestConversationMessageWindow(page, pendingMessageWindowRequests, direction);
                }
            },
            runtime: {
                on: (target, event, handler, options) => page.page.pageResources.on(target, event, handler, options),
                createDebouncedHandler: (functionValue, delay) => page.page.services.createDebouncedHandler(functionValue, delay),
                setTimer: (functionValue, delay) => {
                    const timer = page.page.pageResources.setTimer(functionValue, delay);
                    if (timer === null) {
                        throw new Error('Chat page timer initialization failed');
                    }
                    return timer;
                },
                clearTimer: (timer) => page.page.pageResources.clearTimer(timer)
            }
        })
    );
};

const initializeConversationSettingsManager = (page: ChatControllerInitializationContext): void => {
    if (page.runtime.configurationRuntime.hasConversationSettings()) {
        return;
    }
    const conversationSettingsHost: ConversationSettingsHost = {
        owner: page.page.services.mountScope,
        view: {
            on: (target, eventName, handler) => page.page.pageResources.on(target, eventName, handler),
            createElement: (tag, options, content) => page.page.pageElements.createElement(tag, options, content),
            appendToElement: (parent, child) => page.page.pageDom.append(parent, child),
            setUIValue: (element, value, options) => page.page.pageElements.setValue(element, value === null ? null : value === undefined ? undefined : String(value), options),
            updateHTML: (element, html, options?: { escape?: boolean }) => page.page.pageDom.updateHtml(element, html, options),
            updateText: (element, text) => page.page.pageDom.updateText(element, text),
            updateAttribute: (element, attr, value) => page.page.pageDom.updateAttribute(element, attr, value),
            updateProperty: (element, prop, value) => page.page.pageDom.updateProperty(element, prop, value),
            toggleClassName: (element, className, add) => page.page.pageDom.toggleClass(element, className, add),
            getIconSync: (name, options) => page.sessions.presentation.cachedIcon(name, options),
            dom: {
                getDocument: () => page.platform.dom.getDocument(),
                getData: (element, key) => page.platform.dom.getData(element, key),
                setStyle: (element, prop, value) => page.platform.dom.setStyle(element, prop, value)
            }
        },
        data: {
            storage: page.state.settings.storage,
            api: page.platform.api,
            conversationManager: {
                ensureConversationPersisted: (conversation) => page.runtime.conversationRuntime.requireConversation().ensureConversationPersisted(conversation),
                updateConversationSettings: async (conversationId, patch) => {
                    const result = await page.runtime.conversationRuntime.requireConversation().updateConversationSettings(conversationId, patch);
                    if (Object.hasOwn(patch, 'workspacePath')) page.state.preferences.invalidateWorkspaceUpdate(conversationId);
                    return result;
                }
            },
            storageManager: {
                saveState: (force?: boolean) => page.runtime.conversationRuntime.requireStorage().saveState(force)
            },
            isPeopleConversation: () => page.state.conversationState.peopleThreadId !== null,
            getCurrentConversation: () => page.sessions.conversationView.current(),
            getCurrentModel: () => page.state.conversationState.currentModel,
            awaitListingTask: createDirectoryListingTaskObserver(async () => await page.page.streaming.ensureRuntime()),
            isConversationExecuting: (conversationId) => page.sessions.conversationView.isExecuting(conversationId)
        },
        rag: {
            getRagIngestionStatus: (conversationId) => page.sessions.messageSending.rag.statusForConversation(conversationId)
        },
        workflow: {
            isAdmin: () => getAuthManager().isAdmin(),
            applyMcpConfigToConversationModelSettings: (conversationId, config) => page.state.preferences.applyMcpConfig(conversationId, config),
            captureWorkspaceUpdate: (conversationId) => page.state.preferences.captureWorkspaceUpdate(conversationId),
            updateConversationWorkspacePathConfig: (conversationId, config) => page.state.preferences.updateWorkspacePath(conversationId, config),
            prepareMcpDefaultsProjection: () => page.state.preferences.prepareMcpDefaultsProjection(),
            prepareRagDefaultsProjection: () => page.state.preferences.prepareRagDefaultsProjection(),
            runWithBoundary: <T>(name: string, functionValue: () => Promise<T> | T) => page.page.pageLifecycle.run(name, functionValue),
            showNotification: (message, type, duration) => page.page.feedback.show(message, type, duration),
            setConversationSettingsSavePlan: (plan) => page.runtime.configurationRuntime.requireConfiguration().setConversationSettingsSavePlan(plan),
            activateConversationSettingsTab: (tabId) => page.sessions.configurationSession.openTab(tabId),
            ensureModelStream: () => page.sessions.modelSession.ensureStream(),
            get modelStreamHasPayload() {
                return page.state.conversationState.modelStreamHasPayload;
            },
            get models() {
                return page.state.conversationState.models;
            },
            invalidateChatMarkup: (scope) => page.sessions.conversationView.invalidate(scope),
            renderCurrentConversation: () => page.sessions.conversationView.renderCurrent({ untilShown: true }),
            refreshTokenCounterPreview: () => page.sessions.composer.refreshTokenCounterPreview()
        }
    };
    page.runtime.configurationRuntime.initializeConversationSettings(
        new ChatConversationSettingsManager({
            host: conversationSettingsHost
        })
    );
};

const loadSoaiPathImagePreview = async (page: ChatControllerInitializationContext, record: SoaiPathDraftRecord, signal: AbortSignal): Promise<string | null> => {
    const conversationId = page.state.conversationState.currentConversationId;
    if (!conversationId || !isPlainObject(record) || !isPlainObject(record.contentPart)) {
        return null;
    }
    const contentPart = cloneSoaiPathDraftRecordContentPart(record);
    const response = await page.platform.api.request('GET', buildWebuiConversationSoaiPathThumbnailPath(conversationId, contentPart), null, { rawResponse: true, signal });
    if (!(typeof Response === 'function' && response instanceof Response)) {
        throw new Error('SoAI path image preview download did not return a Response');
    }
    const contentType = response.headers.get('content-type')?.toLowerCase() ?? '';
    if (!response.ok || contentType.includes('application/json')) {
        return null;
    }
    if (signal.aborted || page.state.conversationState.currentConversationId !== conversationId) {
        return null;
    }
    const blob = await response.blob();
    if (signal.aborted || page.state.conversationState.currentConversationId !== conversationId) {
        return null;
    }
    return URL.createObjectURL(blob);
};

const initializeAttachmentManager = (page: ChatControllerInitializationContext, logger: Logger): void => {
    if (page.runtime.composerSurface.hasAttachments()) {
        return;
    }
    const withdrawPhysicalUpload = page.platform.api.webui.chat.attachments.withdrawUpload;
    const uiManager = page.runtime.composerSurface.requireUi();
    const tasks = requireTaskOperationsApi();
    const transfers = new ChatAttachmentTransfers(
        tasks,
        () => page.state.conversationState.currentConversationId,
        (conversationId, clientId) => withdrawPhysicalUpload(conversationId, clientId)
    );
    const attachmentProcessor = new ChatAttachmentProcessor(page.platform.api);
    page.runtime.composerSurface.initializeAttachments(
        new ChatAttachmentManager({
            transfers,
            captureIntake: () => captureChatAttachmentIntake(page),
            attachmentProcessor,
            uiManager,
            logger,
            errorHandler: (error, title, message) => {
                page.page.feedback.handle(error, title, { presentation: 'inline' });
                page.page.feedback.error(message);
            },
            withdrawPhysicalUpload: (conversationId, clientAttachmentId) => withdrawPhysicalUpload(conversationId, clientAttachmentId, { signal: page.page.pageLifecycle.signal() ?? undefined }),
            loadSoaiPathImagePreview: (record, signal) => loadSoaiPathImagePreview(page, record, signal),
            loadAttachmentDraft: (conversationId, signal) => page.platform.api.webui.chat.draft.get(conversationId, { signal, timeoutMs: 5000 }),
            loadPhysicalAttachmentStatus: (conversationId, attachmentId, signal) => page.platform.api.webui.chat.attachments.get(conversationId, attachmentId, { signal, timeoutMs: 5000 }),
            subscribeConnected: (listener) => subscribeManagedWebSocketContract({ label: 'ChatAttachments', contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.connected, handler: listener }),
            subscribeAttachmentChanged: (listener) => subscribeManagedWebSocketContract({ label: 'ChatAttachments', contract: WEBSOCKET_EVENT_CONTRACTS.attachment.conversationChanged, handler: listener })
        })
    );
    page.page.pageResources.track(
        transfers.subscribeChanges(() => {
            uiManager.updateAttachmentsPreview();
            uiManager.updateInputState();
        })
    );
    bindWorkspaceRefresh(page, logger);
};

const initializeAudioManager = (page: ChatControllerInitializationContext): void => {
    if (page.sessions.voiceSession.hasAudio()) {
        return;
    }
    page.sessions.voiceSession.initializeAudio(
        new ChatAudioManager({
            apiClient: page.platform.api,
            timers: page.page.pageResources.tracker,
            resolveSttModel: () => resolveVoiceSttSettings(page.state.settings.parameters).model,
            beforeStart: async () => {
                await page.sessions.voiceSession.stopCallBeforeRecording();
            },
            onStateChange: (state, intent) => page.sessions.elements.updateMicrophoneButtonState(state, intent),
            onRecordingSnapshotChange: (snapshot) => page.sessions.voiceSession.handleAudioSnapshot(snapshot, (nextSnapshot) => page.runtime.composerSurface.requireUi().updateAudioRecordingPreview(nextSnapshot)),
            onError: (err, title, options) => page.page.feedback.handle(err, title, options),
            onTerminalOutcome: (outcome) => page.sessions.voiceSession.handleAudioTerminal(outcome, (text) => page.sessions.composer.insertTranscription(text))
        })
    );
};

const initializeTtsManager = (page: ChatControllerInitializationContext): void => {
    if (page.sessions.voiceSession.hasSpeech()) {
        return;
    }
    page.sessions.voiceSession.initializeSpeech(new ChatTtsManager({ apiClient: page.platform.api }));
};

export { initializeConversationSettingsManager, initializeUIManager, initializeAttachmentManager, initializeAudioManager, initializeTtsManager };
