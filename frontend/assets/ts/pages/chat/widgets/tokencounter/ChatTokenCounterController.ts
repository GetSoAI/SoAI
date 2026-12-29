/* SoAI - Chat page token counter controller [frontend/assets/ts/pages/chat/widgets/tokencounter/ChatTokenCounterController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { SelectionStorage } from '@core/storage/storedCycle.ts';
import { i18n } from '@core/i18n/index.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { WebSocketEventBatchSubscribe } from '@core/realtime/websocketBatchSubscription.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { resolveContextBudgetErrorMessage } from '@features/chat/public.ts';
import { normalizeTokenCounterId, shouldRequestTokenCountForConversationEvent } from '@pages/chat/widgets/tokencounter/guards.ts';
import type { ChatTokenCountErrorEvent, ChatTokenCountResultEvent, ConversationBoundEvent } from '@core/realtime/eventcontracts/chatControlContracts.ts';
import type { ConversationUpdatedEvent } from '@core/realtime/eventcontracts/conversationContracts.ts';
import type { TokenCounterHost } from '@pages/chat/widgets/tokencounter/contracts.ts';
import { renderTokenCounter, resolveTokenCounterErrorState } from '@pages/chat/widgets/tokencounter/view.ts';
import { TokenCounterSessionStateManager } from '@pages/chat/widgets/tokencounter/TokenCounterSessionStateManager.ts';
import { TokenCounterRequestCoordinator, buildTokenCounterRequestPayload } from '@pages/chat/widgets/tokencounter/tokenCounterRequestCoordinator.ts';
import { TokenCounterStreamController } from '@pages/chat/widgets/tokencounter/TokenCounterStreamController.ts';
import { subscribeTokenCounterEvents } from '@pages/chat/widgets/tokencounter/events.ts';
import { TokenCounterUsageRateTracker } from '@pages/chat/widgets/tokencounter/tokenCounterUsageRateTracker.ts';

interface TokenCounterWebSocket {
    sendMessage(payload: JsonObject, options?: { waitForConnection?: boolean; timeoutMs?: number }): Promise<void>;
}

class ChatTokenCounterController {
    readonly #host: TokenCounterHost;
    readonly #getSteeringTargetInputId: () => string | null;
    readonly #requestDebounce: ((reason: string) => void) & { cancel: () => void };
    readonly #usageTracker = new TokenCounterUsageRateTracker();
    readonly #requestCoordinator: TokenCounterRequestCoordinator;
    readonly #streamController: TokenCounterStreamController;
    readonly #sessionState: TokenCounterSessionStateManager;
    readonly #subscriptions = new ResourceTracker();
    readonly #eventSubscribe: WebSocketEventBatchSubscribe | undefined;
    #initialized: boolean = false;

    constructor(options: { storage?: SelectionStorage; getSteeringTargetInputId: () => string | null; host: TokenCounterHost; ws: TokenCounterWebSocket; eventSubscribe?: WebSocketEventBatchSubscribe }) {
        this.#sessionState = new TokenCounterSessionStateManager(options.storage);
        this.#host = options.host;
        this.#getSteeringTargetInputId = options.getSteeringTargetInputId;
        this.#requestCoordinator = new TokenCounterRequestCoordinator({ getSteeringTargetInputId: options.getSteeringTargetInputId, host: options.host, ws: options.ws, usageTracker: this.#usageTracker });
        this.#eventSubscribe = options.eventSubscribe;
        this.#streamController = new TokenCounterStreamController({
            host: options.host,
            usageTracker: this.#usageTracker,
            getActiveConversationId: () => this.#sessionState.activeConversationId,
            getMode: () => this.#sessionState.mode,
            render: (reason) => this.#render(reason),
            onStreamStarted: () => {
                this.#requestDebounce.cancel();
                this.#requestCoordinator.resetActiveRequestId();
                this.#requestIfEnabledAndActive('streamStarted');
            },
            onStreamTerminal: () => this.#requestIfEnabledAndActive('streamTerminal')
        });
        this.#requestDebounce = options.host.createDebouncedHandler((reason: string) => {
            this.#requestTokenCount(reason);
        }, 250);
    }

    #handleConversationUpdated(event: ConversationUpdatedEvent): void {
        if (!shouldRequestTokenCountForConversationEvent(event, this.#sessionState.activeConversationId)) {
            return;
        }
        this.#requestIfEnabledAndActive('conversationUpdated');
    }

    #handleConversationBoundRequest(event: ConversationBoundEvent, reason: string): void {
        if (normalizeTokenCounterId(event.convId) !== this.#sessionState.activeConversationId) {
            return;
        }
        this.#requestIfEnabledAndActive(reason);
    }

    #canPreviewSteeringDraft(): boolean {
        return this.#getSteeringTargetInputId() !== null && (this.#sessionState.draftText.trim().length > 0 || this.#host.getDraftAttachmentContent().length > 0);
    }

    #requestIfEnabledAndActive(reason: string): void {
        if (this.#host.isPageTerminating() || !this.#host.isTokenCounterInputActionEnabled() || !this.#sessionState.isActive || (this.#usageTracker.isStreamActive && !this.#canPreviewSteeringDraft())) {
            return;
        }
        this.#requestDebounce(reason);
    }

    initialize(): void {
        if (this.#initialized) {
            return;
        }
        this.#initialized = true;
        try {
            this.handleConversationChanged(this.#host.getCurrentConversationId());
            this.handleModelChanged(this.#host.getCurrentModel());
            this.noteDraftChanged(this.#host.getDraftText());
            this.syncEnabledState();
            this.#subscriptions.track(this.#host.subscribeDraftAttachmentChanges(() => this.noteDraftAttachmentsChanged()));
            this.#subscriptions.track(
                subscribeTokenCounterEvents({
                    ...(this.#eventSubscribe ? { subscribe: this.#eventSubscribe } : {}),
                    handlers: {
                        tokenCountResult: (event) => this.#handleTokenCountResult(event),
                        tokenCountError: (event) => this.#handleTokenCountError(event),
                        conversationUpdated: (event) => this.#handleConversationUpdated(event),
                        knowledgePromptStateChanged: (event) => this.#handleConversationBoundRequest(event, 'knowledgePromptStateChanged'),
                        agentModeChanged: (event) => this.#handleConversationBoundRequest(event, 'agentModeChanged'),
                        skillsChanged: (event) => {
                            if (event.conversationId !== this.#sessionState.activeConversationId) return;
                            this.#resetTokenCounterState({ resetNotificationSuppression: false, clearUsage: true, preserveActiveStream: true });
                            this.#requestIfEnabledAndActive('skillsChanged');
                            this.#render('skillsChanged');
                        }
                    }
                })
            );
            this.#streamController.initialize();
        } catch (subscriptionError) {
            const normalizedError = ensureError(subscriptionError);
            this.#subscriptions.cleanup();
            this.#streamController.dispose();
            this.#requestDebounce.cancel();
            this.#requestCoordinator.resetActiveRequestId();
            this.#initialized = false;
            throw normalizedError;
        }
    }

    dispose(): void {
        this.#subscriptions.cleanup();
        this.#initialized = false;
        this.#requestDebounce.cancel();
        this.#requestCoordinator.resetActiveRequestId();
        this.#streamController.dispose();
        this.#sessionState.reset();
    }

    #resetTokenCounterState(options: { resetActiveRequestId?: boolean; resetNotificationSuppression?: boolean; resetCompactionWarningSuppression?: boolean; resetPendingPersistence?: boolean; clearUsage?: boolean; preserveActiveStream?: boolean } = {}): void {
        if (options.resetActiveRequestId !== false) {
            this.#requestCoordinator.resetActiveRequestId();
        }
        this.#usageTracker.clearSteeringPreview();
        const preserveActiveStream = options.preserveActiveStream === true && this.#usageTracker.isStreamActive;
        if (!preserveActiveStream) {
            this.#streamController.reset();
        }
        if (options.clearUsage === true && !preserveActiveStream) {
            this.#usageTracker.clearUsage();
        }
        this.#sessionState.reset({
            ...options,
            resetCompactionWarningSuppression: options.resetCompactionWarningSuppression ?? options.resetNotificationSuppression !== false
        });
    }

    syncEnabledState(): void {
        if (this.#host.isPageTerminating()) {
            this.#requestDebounce.cancel();
            return;
        }
        const enabled = this.#host.isTokenCounterInputActionEnabled();
        const requestReason = this.#sessionState.syncEnabledState(enabled);
        if (!enabled) {
            this.#requestDebounce.cancel();
            this.#resetTokenCounterState({ clearUsage: true });
        } else if (requestReason !== null) {
            this.#streamController.replayActiveStream();
            this.#requestIfEnabledAndActive(requestReason);
        }
        this.#render('syncEnabledState');
    }

    handleConversationRendered(conversationId: string | null): void {
        const previousConversationId = this.#sessionState.activeConversationId;
        this.handleConversationChanged(conversationId);
        if (previousConversationId === this.#sessionState.activeConversationId && this.#sessionState.activeConversationId !== null) {
            this.#requestIfEnabledAndActive('conversationRendered');
        }
        this.#render('conversationRendered');
    }

    noteConversationContentCommitted(): void {
        if (this.#sessionState.activeConversationId) {
            this.#requestIfEnabledAndActive('conversationContentCommitted');
        }
    }

    handleConversationChanged(conversationId: string | null): void {
        if (!this.#sessionState.handleConversationChanged(conversationId)) {
            return;
        }
        this.#resetTokenCounterState({ clearUsage: true });
        this.#streamController.replayActiveStream();
        this.#requestIfEnabledAndActive('conversationChanged');
    }

    handleConversationPersisted(conversationId: string): void {
        const normalized = normalizeTokenCounterId(conversationId);
        if (this.#host.isPageTerminating() || !normalized || !this.#sessionState.handleConversationPersisted(conversationId, this.#host.isTokenCounterInputActionEnabled(), this.#host.isConversationPersisted(normalized))) {
            return;
        }
        this.#requestDebounce('conversationPersisted');
    }

    handleModelChanged(modelId: string | null): void {
        if (!this.#sessionState.handleModelChanged(modelId)) {
            return;
        }
        this.#resetTokenCounterState({ resetNotificationSuppression: false, clearUsage: true, preserveActiveStream: true });
        this.#requestIfEnabledAndActive('modelChanged');
    }

    noteDraftChanged(value: string): void {
        if (!this.#sessionState.noteDraftChanged(value)) {
            return;
        }
        this.#resetTokenCounterState({ resetNotificationSuppression: false, preserveActiveStream: true });
        this.#requestIfEnabledAndActive('draftChanged');
    }

    noteDraftAttachmentsChanged(): void {
        this.#resetTokenCounterState({ resetNotificationSuppression: false, preserveActiveStream: true });
        this.#requestIfEnabledAndActive('draftAttachmentsChanged');
    }

    noteRequestParametersChanged(reason?: 'modelRuntimeChanged'): void {
        this.#resetTokenCounterState({ resetNotificationSuppression: false, clearUsage: reason === 'modelRuntimeChanged', preserveActiveStream: true });
        if (reason === 'modelRuntimeChanged' && this.#sessionState.isActive) this.#render('parametersChanged');
        this.#requestIfEnabledAndActive('parametersChanged');
    }

    cycleMode(): void {
        if (this.#host.isPageTerminating() || !this.#host.isTokenCounterInputActionEnabled()) {
            return;
        }
        const result = this.#sessionState.cycleMode();
        if (result.requestReason) {
            this.#requestDebounce(result.requestReason);
        }
        this.#render(result.renderReason);
    }

    #showTokenCountFailure(message: string): void {
        if (this.#host.isPageTerminating()) {
            return;
        }
        if (!this.#sessionState.notificationSuppressed) {
            this.#sessionState.markNotificationShown();
            this.#host.feedback.show(message, 'warning', 5000);
        }
    }

    #showCompactionWarning(code: string | null): void {
        if (code === null) {
            this.#sessionState.clearCompactionWarningSuppression();
            return;
        }
        if (this.#host.isPageTerminating() || this.#sessionState.compactionWarningSuppressed) {
            return;
        }
        const message = resolveContextBudgetErrorMessage(code, null);
        if (message === null) {
            return;
        }
        this.#sessionState.markCompactionWarningShown();
        this.#host.feedback.show(message, 'warning', 5000);
    }

    #render(_reason: string): void {
        if (this.#host.isPageTerminating()) {
            return;
        }
        const enabled = this.#host.isTokenCounterInputActionEnabled();
        renderTokenCounter({ host: this.#host, enabled, mode: this.#sessionState.mode, usageTracker: this.#usageTracker });
    }

    #requestTokenCount(_reason: string): void {
        if (this.#host.isPageTerminating() || !this.#host.isTokenCounterInputActionEnabled() || !this.#sessionState.isActive || (this.#usageTracker.isStreamActive && !this.#canPreviewSteeringDraft())) {
            return;
        }
        const conversationId = this.#sessionState.activeConversationId;
        if (!conversationId) {
            this.#resetTokenCounterState({ clearUsage: true });
            this.#render('noConversation');
            return;
        }
        if (!this.#host.isConversationPersisted(conversationId)) {
            this.#sessionState.markAwaitingPersistence(conversationId);
            this.#resetTokenCounterState({ resetNotificationSuppression: false, resetPendingPersistence: false });
            this.#render('conversationNotPersisted');
            return;
        }
        const hasSelectableModels = this.#host.hasSelectableModels();
        const payload = hasSelectableModels ? buildTokenCounterRequestPayload(this.#host, this.#sessionState.draftText, this.#getSteeringTargetInputId()) : null;
        if (!payload) {
            this.#resetTokenCounterState({ resetNotificationSuppression: false, clearUsage: true });
            this.#render('tokenCountMissingModel');
            return;
        }
        this.#requestCoordinator.requestTokenCount({
            conversationId,
            openAiRequest: payload.openAiRequest,
            draftUserText: payload.draftUserText,
            draftAttachmentContent: payload.draftAttachmentContent,
            targetInputId: payload.targetInputId ?? null,
            onFailure: () => {
                this.#resetTokenCounterState({ resetActiveRequestId: false, resetNotificationSuppression: false, preserveActiveStream: true });
                this.#showTokenCountFailure(i18n.t('chat.tokenCounter.countFailed'));
                this.#render('tokenCountSendFailed');
            }
        });
    }

    #handleTokenCountResult(event: ChatTokenCountResultEvent): void {
        if (this.#host.isPageTerminating()) {
            this.#requestCoordinator.resetActiveRequestId();
            return;
        }
        if (!this.#requestCoordinator.handleTokenCountResult(event)) {
            return;
        }
        this.#sessionState.clearNotificationSuppression();
        this.#showCompactionWarning(event.compactionWarning);
        this.#render('tokenCountResult');
    }

    #handleTokenCountError(event: ChatTokenCountErrorEvent): void {
        if (this.#host.isPageTerminating()) {
            this.#requestCoordinator.resetActiveRequestId();
            return;
        }
        if (!this.#requestCoordinator.handleTokenCountError(event)) {
            return;
        }
        const errorState = resolveTokenCounterErrorState(event);
        this.#resetTokenCounterState({ resetActiveRequestId: false, resetNotificationSuppression: false, clearUsage: true, preserveActiveStream: true });
        if (errorState.usage) {
            if (this.#usageTracker.isStreamActive) this.#usageTracker.setSteeringPreview(errorState.usage);
            else this.#usageTracker.setPromptUsageSnapshot(errorState.usage);
        }
        this.#showTokenCountFailure(errorState.notificationMessage);
        this.#render('tokenCountError');
    }
}

export { ChatTokenCounterController };
