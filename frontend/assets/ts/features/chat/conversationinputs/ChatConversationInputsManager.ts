/* SoAI - Durable conversation input admission and observation [frontend/assets/ts/features/chat/conversationinputs/ChatConversationInputsManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CHAT_STREAM_STEER_INTERRUPTED_CODE, type ConversationInputActiveState, type ConversationInputLifecycleState } from '@core/chat/protocols.ts';
import { isConversationInputTerminalState } from '@core/chat/conversationInputLifecycle.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { LatestRequestController } from '@core/concurrency/latestRequest.ts';
import { raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { generateSecureId } from '@core/primitives/idGenerator.ts';
import { windowIdentity } from '@core/runtime/windowIdentity.ts';
import type { ConversationInputTerminalEvent, ConversationInputsChangedEvent } from '@core/realtime/eventcontracts/chatControlContracts.ts';
import type { ConversationContract } from '@features/chat/ChatTypes.ts';
import { serializeContentPreviewFeedback } from '@features/chat/chatstreamservice/streamStartPayload.ts';
import { markContentPreviewFeedbackDelivered, resolveLatestPendingContentPreviewFeedback } from '@features/chat/contentPreviewFeedbackState.ts';
import type { ConversationInputAdmission } from '@core/api/contracts/chatQueueDraftContracts.ts';
import type { ConversationRegenerationReceipt, ConversationRegenerationRequest } from '@core/api/contracts/webuiMessageRegenerationContracts.ts';
import type { ChatConversationInputsManagerDependencies, ConversationInput, ConversationInputQueueRead, RetryableConversationRegeneration } from '@features/chat/conversationinputs/ConversationInputTypes.ts';
import { buildConversationInputEnqueueRequest, ConversationInputEnqueueRequests, type ConversationInputEnqueuePayload } from '@features/chat/conversationinputs/conversationInputEnqueueRequest.ts';
import { ConversationRegenerationRetryStore } from '@features/chat/conversationinputs/ConversationRegenerationRetryStore.ts';
import { ConversationInputSettlementReconciler } from '@features/chat/conversationinputs/ConversationInputSettlementReconciler.ts';
import { ConversationInputStateStore } from '@features/chat/conversationinputs/ConversationInputStateStore.ts';
import { appendFailureHistory, ConversationInputRefreshQueue, syncConversationInputs } from '@features/chat/conversationinputs/conversationInputSync.ts';
import { recoverAmbiguousRegenerationAdmission } from '@features/chat/conversationinputs/regenerationAdmissionRecovery.ts';
import { recoverLatestConversationRegeneration } from '@features/chat/conversationinputs/regenerationStatusRecovery.ts';
import { normalizeConversationId } from '@features/chat/validation/ids.ts';

class ChatConversationInputsManager {
    readonly #dependencies: ChatConversationInputsManagerDependencies;
    readonly #store = new ConversationInputStateStore();
    readonly #lifecycleController = new AbortController();
    readonly #enqueueRequests = new ConversationInputEnqueueRequests();
    readonly #clientId = windowIdentity.current();
    readonly #refreshQueue: ConversationInputRefreshQueue;
    readonly #settlements: ConversationInputSettlementReconciler;
    readonly #regenerationRetries = new ConversationRegenerationRetryStore();
    readonly #latestRegenerationReads = new Map<string, LatestRequestController>();
    #unsubscribe: (() => void) | null = null;
    #initialized = false;
    #disposed = false;

    constructor(dependencies: ChatConversationInputsManagerDependencies) {
        this.#dependencies = dependencies;
        this.#refreshQueue = new ConversationInputRefreshQueue(dependencies, this.#store, this.#lifecycleController.signal, async (conversationId, signal) => {
            await syncConversationInputs({ conversationId, dependencies, store: this.#store, signal });
            if (signal.aborted) return;
            this.#withdrawRegenerationRetryWhileActive(conversationId);
            await this.#settlements.reconcile(conversationId);
        });
        this.#settlements = new ConversationInputSettlementReconciler({ store: this.#store, signal: this.#lifecycleController.signal, reconcileSettledConversationInputs: dependencies.reconcileSettledConversationInputs });
    }

    initialize(): void {
        if (this.#initialized || this.#disposed) {
            return;
        }
        this.#initialized = true;
        const subscribe = this.#dependencies.subscribeConversationInputEvents;
        if (subscribe) {
            this.#unsubscribe = subscribe({
                connected: () => this.#invalidateQueue(false),
                disconnected: () => this.#invalidateQueue(true),
                invalidated: () => this.#invalidateQueue(),
                inputsChanged: (event) => this.#handleChangedEvent(event),
                inputTerminal: async (event) => await this.#handleTerminalEvent(event)
            });
        }
    }

    dispose(): void {
        if (this.#disposed) {
            return;
        }
        this.#disposed = true;
        this.#lifecycleController.abort();
        this.#unsubscribe?.();
        this.#unsubscribe = null;
        this.#settlements.dispose();
        for (const latestRead of this.#latestRegenerationReads.values()) latestRead.invalidate();
        this.#latestRegenerationReads.clear();
        this.#regenerationRetries.reset();
        this.#store.reset();
    }

    getQueuedPrompts(conversationId: string): ConversationInput[] {
        return this.#store.getQueuedInputs(conversationId);
    }

    hasDispatchingInput(conversationId: string): boolean {
        return this.#store.hasDispatchableHead(conversationId);
    }

    getSteeringTargetInputId(conversationId: string): string | null {
        return this.#store.getSteeringTargetInputId(conversationId);
    }

    getRetryableRegeneration(conversationId: string): RetryableConversationRegeneration | null {
        return this.#store.hasActiveInputs(conversationId) ? null : this.#regenerationRetries.get(conversationId);
    }

    async retryRegeneration(conversationId: string, inputId: string, expectedLastModifiedAtMs: number): Promise<void> {
        const retry = this.#regenerationRetries.requireInput(conversationId, inputId);
        await this.regenerate(retry.conversationId, {
            expectedLastModifiedAtMs,
            target: null,
            retryInputId: inputId,
            contentPreviewFeedback: retry.regeneration.contentPreviewFeedback,
            previewContractFeedback: retry.regeneration.previewContractFeedback
        });
        this.#regenerationRetries.clearIfMatches(retry.conversationId, inputId);
        this.#dependencies.updateInputQueuePreview();
    }

    handleConversationRendered(conversationId: string | null): void {
        if (this.#disposed) return;
        this.initialize();
        const changedConversationId = this.#store.recordRenderedConversation(conversationId);
        this.#refreshQueue.dismissWarningOutside(conversationId);
        if (changedConversationId) {
            this.#recoverLatestRegenerationNoncritical(changedConversationId);
            this.#refreshQueue.request(changedConversationId, 'Failed to load conversation inputs');
        }
    }

    async regenerate(conversationId: string, request: Omit<ConversationRegenerationRequest, 'clientId' | 'clientRequestId'>): Promise<ConversationRegenerationReceipt> {
        this.initialize();
        const normalizedConversationId = normalizeConversationId(conversationId);
        if (!normalizedConversationId) throw new Error('Conversation regeneration requires a valid conversation id.');
        const clientRequestId = generateSecureId({ prefix: 'regenerate_req', separator: '_' });
        const admissionRequest: ConversationRegenerationRequest = {
            ...request,
            clientId: this.#clientId,
            clientRequestId
        };
        const regenerationApi = this.#dependencies.regenerationApi;
        if (!regenerationApi) throw new Error('Conversation regeneration API is unavailable.');
        this.#store.beginAdmission(normalizedConversationId);
        try {
            const receipt = await recoverAmbiguousRegenerationAdmission({
                admit: async () => await regenerationApi.regenerate(normalizedConversationId, admissionRequest),
                readReceipt: async () => await regenerationApi.regenerationStatus(normalizedConversationId, this.#clientId, clientRequestId),
                signal: this.#lifecycleController.signal
            });
            this.#applyRegenerationReceipt(normalizedConversationId, receipt);
            this.#refreshQueue.request(normalizedConversationId, 'Failed to reconcile admitted conversation regeneration');
            return receipt;
        } finally {
            this.#store.completeAdmission(normalizedConversationId);
        }
    }

    handleStreamTerminal(conversationId: string): void {
        this.#refreshQueue.request(conversationId, 'Failed to reconcile terminal conversation inputs');
    }

    async enqueue(conversationId: string, payload: ConversationInputEnqueuePayload, conversation?: ConversationContract): Promise<ConversationInputAdmission & { settleDraft?: () => void }> {
        this.initialize();
        const normalizedConversationId = normalizeConversationId(conversationId);
        if (!normalizedConversationId) {
            throw new Error('Conversation input enqueue requires a valid conversation id.');
        }
        const feedback = payload.intent === 'queued' && conversation?.id === normalizedConversationId ? resolveLatestPendingContentPreviewFeedback(conversation) : null;
        const request = buildConversationInputEnqueueRequest(payload, this.#clientId);
        if (feedback !== null) request.contentPreviewFeedback = serializeContentPreviewFeedback(feedback.feedback);
        const conversationInputsApi = this.#dependencies.conversationInputsApi;
        this.#store.beginAdmission(normalizedConversationId);
        try {
            const { receipt, feedbackMatches, settleDraft } = await this.#enqueueRequests.admit(normalizedConversationId, request, conversationInputsApi, this.#lifecycleController.signal, payload.draftSubmission);
            if (this.#lifecycleController.signal.aborted) return receipt;
            if (feedback !== null && feedbackMatches) markContentPreviewFeedbackDelivered(feedback.message, feedback.feedback);
            const isDispatchableHead = this.#applyAdmissionReceipt(normalizedConversationId, receipt, (state) => ({ ...receipt, state }));
            this.#refreshQueue.request(normalizedConversationId, 'Failed to reconcile admitted conversation input');
            if (payload.retainUntilDraftSettlement === true) return { ...receipt, isDispatchableHead, settleDraft };
            settleDraft();
            return { ...receipt, isDispatchableHead };
        } finally {
            this.#store.completeAdmission(normalizedConversationId);
        }
    }

    async cancelPrompt(conversationId: string, inputId: string): Promise<void> {
        this.initialize();
        const normalizedConversationId = normalizeConversationId(conversationId);
        const normalizedInputId = toTrimmedString(inputId);
        if (!normalizedConversationId || !normalizedInputId) {
            return;
        }
        const signal = this.#lifecycleController.signal;
        throwIfAborted(signal);
        try {
            await raceWithAbortSignal(this.#dependencies.conversationInputsApi.cancel(normalizedConversationId, normalizedInputId), signal);
        } catch (error) {
            this.#refreshQueue.request(normalizedConversationId, 'Failed to reconcile unsuccessful conversation input cancellation');
            throw ensureError(error);
        }
        throwIfAborted(signal);
        this.#store.recordCancelledInput(normalizedConversationId, normalizedInputId);
        if (this.#dependencies.getCurrentConversationId() === normalizedConversationId) {
            this.#dependencies.updateInputQueuePreview();
        }
        this.#refreshQueue.request(normalizedConversationId, 'Failed to reconcile cancelled conversation input');
    }

    async resumeHeldPrompts(conversationId: string): Promise<void> {
        this.initialize();
        const normalizedConversationId = normalizeConversationId(conversationId);
        if (!normalizedConversationId) return;
        const signal = this.#lifecycleController.signal;
        await raceWithAbortSignal(this.#dependencies.conversationInputsApi.resume(normalizedConversationId), signal);
        throwIfAborted(signal);
        this.#refreshQueue.request(normalizedConversationId, 'Failed to reconcile resumed conversation inputs');
    }

    getQueueRead(conversationId: string): ConversationInputQueueRead | null {
        return this.#store.getQueueRead(conversationId);
    }

    hasActiveMessageInput(conversationId: string, messageId: number): boolean {
        return this.#store.hasActiveMessageInput(conversationId, messageId);
    }

    onMessageResubmitted(conversationId: string, messageId: number): void {
        this.#store.supersedeMessageFailure(conversationId, messageId);
        this.#refreshQueue.request(conversationId, 'Failed to reconcile a resubmitted Chat message');
    }

    async loadOlderFailures(conversationId: string): Promise<void> {
        const snapshot = this.#store.getQueueRead(conversationId);
        const cursor = snapshot?.nextFailureCursor;
        if (!snapshot || !cursor || snapshot.stale || this.#disposed) return;
        const revision = snapshot.failureHistoryRevision;
        const signal = this.#lifecycleController.signal;
        const response = await this.#dependencies.conversationInputsApi.list(conversationId, { signal, failureCursor: cursor });
        if (signal.aborted || this.#dependencies.getCurrentConversationId() !== conversationId) return;
        const current = this.#store.getQueueRead(conversationId);
        if (current?.failureHistoryRevision === revision && appendFailureHistory(current, cursor, response)) this.#dependencies.updateInputQueuePreview();
    }

    #invalidateQueue(disconnected?: boolean): void {
        if (this.#disposed) return;
        this.#store.invalidateQueueReads(disconnected);
        this.#dependencies.updateInputQueuePreview();
        const conversationId = normalizeConversationId(this.#dependencies.getCurrentConversationId());
        if (disconnected !== true && conversationId) this.#refreshQueue.request(conversationId, 'Failed to refresh conversation inputs');
    }

    #applyRegenerationReceipt(conversationId: string, receipt: ConversationRegenerationReceipt): void {
        if (this.#lifecycleController.signal.aborted || !this.#regenerationRetries.observe(conversationId, receipt)) return;
        if (receipt.materializedMessageId !== undefined) this.#store.supersedeMessageFailure(conversationId, receipt.materializedMessageId, receipt.inputId);
        this.#withdrawRegenerationRetryWhileActive(conversationId);
        this.#applyAdmissionReceipt(conversationId, receipt, (state) => ({
            inputId: receipt.inputId,
            inputType: 'prompt',
            text: '',
            attachmentContent: [],
            acceptedAtMs: receipt.acceptedAtMs,
            ...(receipt.materializedMessageId === undefined ? {} : { materializedMessageId: receipt.materializedMessageId }),
            state,
            isRegeneration: true,
            isHeld: false
        }));
    }

    #applyAdmissionReceipt(conversationId: string, receipt: { inputId: string; state: ConversationInputLifecycleState; isDispatchableHead: boolean }, projectInput: (state: ConversationInputActiveState) => ConversationInput): boolean {
        try {
            if (isConversationInputTerminalState(receipt.state)) {
                this.#store.recordTerminalInput(conversationId, receipt.inputId);
                void this.#settlements.reconcile(conversationId).catch((error) => {
                    if (!this.#lifecycleController.signal.aborted) this.#dependencies.logWarning('Failed to reconcile settled conversation input admission', ensureError(error));
                });
                return false;
            }
            const isDispatchableHead = this.#store.upsertAdmittedInput(conversationId, projectInput(receipt.state), receipt.isDispatchableHead);
            this.#withdrawRegenerationRetryWhileActive(conversationId);
            return isDispatchableHead;
        } catch (error) {
            errorHandler.warn('ChatConversationInputsManager', 'Failed to project admitted conversation input', { error: ensureError(error), conversationId, inputId: receipt.inputId });
            this.#refreshQueue.request(conversationId, 'Failed to reconcile admitted conversation input');
            return false;
        } finally {
            if (this.#dependencies.getCurrentConversationId() === conversationId) this.#dependencies.updateInputQueuePreview();
        }
    }

    #withdrawRegenerationRetryWhileActive(conversationId: string): void {
        if (!this.#store.hasActiveInputs(conversationId)) return;
        this.#latestRegenerationReads.get(conversationId)?.invalidate();
        this.#regenerationRetries.withdraw(conversationId);
    }

    #recoverLatestRegenerationNoncritical(conversationId: string): void {
        const regenerationApi = this.#dependencies.regenerationApi;
        if (!regenerationApi) return;
        const latestRead = this.#latestRegenerationReads.get(conversationId) ?? new LatestRequestController();
        this.#latestRegenerationReads.set(conversationId, latestRead);
        recoverLatestConversationRegeneration({
            conversationId,
            latestRead,
            readStatus: (statusConversationId, signal) => regenerationApi.latestRegenerationStatus(statusConversationId, { signal }),
            applyReceipt: (statusConversationId, receipt) => this.#applyRegenerationReceipt(statusConversationId, receipt),
            signal: this.#lifecycleController.signal,
            logWarning: this.#dependencies.logWarning
        });
    }

    #handleChangedEvent(event: ConversationInputsChangedEvent): void {
        if (this.#disposed) return;
        this.#refreshQueue.request(event.convId, 'Failed to reconcile changed conversation inputs');
    }

    async #handleTerminalEvent(event: ConversationInputTerminalEvent): Promise<void> {
        if (this.#disposed) {
            return;
        }
        if (event.terminalState === 'cancelled' && event.sourceMessageId === null) {
            this.#store.recordCancelledInput(event.convId, event.inputId);
        } else {
            const steerFollows = event.terminalState === 'cancelled' && event.terminalCode === CHAT_STREAM_STEER_INTERRUPTED_CODE;
            this.#store.recordTerminalInput(event.convId, event.inputId, { steerFollows });
        }
        if (this.#dependencies.getCurrentConversationId() === event.convId) {
            this.#dependencies.updateInputQueuePreview();
        }
        this.#recoverLatestRegenerationNoncritical(event.convId);
        this.#refreshQueue.request(event.convId, 'Failed to reconcile terminal conversation input');
        await this.#settlements.reconcile(event.convId);
    }
}

export { ChatConversationInputsManager };
