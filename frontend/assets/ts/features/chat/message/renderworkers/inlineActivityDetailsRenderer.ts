/* SoAI - Chat feature inline activity details renderer [frontend/assets/ts/features/chat/message/renderworkers/inlineActivityDetailsRenderer.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { createAbortError } from '@core/errors/abort.ts';
import { WEB_SEARCH_FAVICON_IMAGE_CLASS } from '@features/chat/message/messageview/webSearchFaviconRendering.ts';
import { deepClone } from '@core/primitives/clone.ts';
import { serverEpochMs } from '@core/time/clock.ts';
import type { SyntaxHighlighter } from '@core/syntaxhighlighter/public.ts';
import { INLINE_ACTIVITY_DETAILS_SIGNATURE_ATTRIBUTE, resolveDirectInlineActivityDetailsRoot, buildInlineActivityDetailsRequestKey, inlineToolDetailsSourceIsUnchanged, isInlineThinkingDetailsProgress, resolveInlineActivityDetailsSignatureFromMessage, type InlineActivityDetailsCancelRequest, type InlineActivityDetailsRenderRequest, type InlineActivityDetailsSignatureCheckRequest } from '@features/chat/message/inlineActivityDetailsIdentity.ts';
import { inlineActivityDetailsIdentitiesMatch, readInlineActivityDetailsSignature, resolveInlineActivityDetailsIdentity } from '@features/chat/message/inlineActivityDetailsLifecycle.ts';
import { clearInlineActivityDetailsPendingState, isInlineActivityDetailsPending } from '@features/chat/message/inlineActivityDetailsPendingState.ts';
import { resolveMessageDomIdFromElement } from '@features/chat/message/messageDomIds.ts';
import { resolveAssistantMessageRevisionNumberFromMessage } from '@features/chat/message/messageSegmentsResolution.ts';
import type { ChatMessage, ConversationContract } from '@features/chat/ChatTypes.ts';
import type { ChatMessageRenderWorkerClient } from '@features/chat/message/renderworkers/chatMessageRenderWorkerClient.ts';
import { commitInlineActivityDetailsRenderFailure, commitInlineActivityDetailsRenderSuccess } from '@features/chat/message/renderworkers/inlineActivityDetailsDomCommit.ts';
import { hydrateInlineToolDetailsMessage } from '@features/chat/message/renderworkers/inlineActivityDetailsToolHydration.ts';
import { isWorkerRenderContextCurrent } from '@features/chat/message/renderworkers/renderContextGuards.ts';
import type { RenderContext } from '@features/chat/messagerenderworker/protocol.ts';
import type { ChatActivityDurationDisplayMode } from '@features/chat/message/messageview/activityDurationDisplay.ts';
import { ShellOutputHydration } from '@features/chat/toolactivity/shellOutputHydration.ts';
import { messageContainsShellOutputActivity } from '@features/chat/toolactivity/toolDetailsHydrationPolicy.ts';

interface ChatMessageInlineActivityDetailsRendererDependencies {
    client: ChatMessageRenderWorkerClient;
    syntaxHighlighter: SyntaxHighlighter;
    isRichTextEnabled: () => boolean;
    isCodeRecognitionEnabled: () => boolean;
    isThinkingFeatureEnabled: () => boolean;
    isShowActivitiesEnabled: () => boolean;
    getActivityDurationDisplayMode: () => ChatActivityDurationDisplayMode;
    isConversationExecuting: (conversationId: string) => boolean;
    getWorkerRenderEpoch: () => number;
    getCurrentConversationId: () => string | null;
    getCurrentConversation: () => ConversationContract | null;
    resolveMessageForDomId: (conversation: ConversationContract, messageDomId: string) => ChatMessage | null;
    handleError: (error: Error, context: string) => void;
    postRenderEffects: (container: Element | null) => void;
    retryPendingRender: (container: Element | null) => void;
}

interface PendingInlineDetailsRender {
    controller: AbortController;
    conversationId: string;
    signature: string;
    item: HTMLElement;
    queuedRequest: InlineActivityDetailsRenderRequest | null;
}

class ChatMessageInlineActivityDetailsRenderer {
    readonly #dependencies: ChatMessageInlineActivityDetailsRendererDependencies;
    readonly #abortByRequestKey: Map<string, PendingInlineDetailsRender>;
    readonly #shellOutputHydration = new ShellOutputHydration();

    constructor(inputArguments: { dependencies: ChatMessageInlineActivityDetailsRendererDependencies }) {
        this.#dependencies = inputArguments.dependencies;
        this.#abortByRequestKey = new Map();
    }

    dispose(): void {
        this.#shellOutputHydration.dispose();
        for (const pending of this.#abortByRequestKey.values()) {
            pending.controller.abort();
            clearInlineActivityDetailsPendingState(pending.item);
        }
        this.#abortByRequestKey.clear();
    }

    reset(): void {
        this.dispose();
    }

    forgetConversation(conversationId: string): void {
        this.#shellOutputHydration.forgetConversation(conversationId);
        for (const [requestKey, pending] of this.#abortByRequestKey) {
            if (pending.conversationId !== conversationId) continue;
            pending.controller.abort();
            clearInlineActivityDetailsPendingState(pending.item);
            this.#abortByRequestKey.delete(requestKey);
        }
    }

    #clearAbortController(requestKey: string, controller: AbortController): void {
        const pending = this.#abortByRequestKey.get(requestKey) ?? null;
        if (pending === null || pending.controller !== controller) {
            return;
        }
        if (!pending.item.isConnected) this.#shellOutputHydration.forget(requestKey);
        if (pending.queuedRequest !== null) return;
        this.#abortByRequestKey.delete(requestKey);
    }

    #isCurrentRequest(requestKey: string, controller: AbortController): boolean {
        const pending = this.#abortByRequestKey.get(requestKey) ?? null;
        return pending !== null && pending.controller === controller;
    }

    #hasCurrentDetailsSignature(inputArguments: InlineActivityDetailsSignatureCheckRequest, nowMs: number): boolean {
        const activitySignature = readInlineActivityDetailsSignature(inputArguments.item);
        if (activitySignature !== inputArguments.signature) {
            return this.#shellOutputHydration.hasWindow(buildInlineActivityDetailsRequestKey({ conversationId: this.#dependencies.getCurrentConversationId() ?? '', messageDomId: resolveMessageDomIdFromElement(inputArguments.item) ?? '', expectedType: inputArguments.expectedType, callId: inputArguments.callId, timelineSequenceIndex: inputArguments.timelineSequenceIndex }));
        }
        return (
            resolveInlineActivityDetailsSignatureFromMessage({
                message: inputArguments.message,
                expectedType: inputArguments.expectedType,
                callId: inputArguments.callId,
                timelineSequenceIndex: inputArguments.timelineSequenceIndex,
                nowMs
            }) === inputArguments.signature
        );
    }

    #resolveCurrentOwnedMessage(requestKey: string, controller: AbortController, item: HTMLElement, identity: InlineActivityDetailsRenderRequest['identity']): ChatMessage | null {
        if (!this.#isCurrentRequest(requestKey, controller) || controller.signal.aborted || !item.isConnected) return null;
        const conversation = this.#dependencies.getCurrentConversation();
        if (conversation === null || conversation.id !== identity.conversationId || this.#dependencies.getCurrentConversationId() !== conversation.id) return null;
        const currentIdentity = resolveInlineActivityDetailsIdentity(item, conversation.id);
        if (currentIdentity === null || !inlineActivityDetailsIdentitiesMatch(currentIdentity, identity)) return null;
        return this.#dependencies.resolveMessageForDomId(conversation, identity.messageDomId);
    }

    #retryPendingRenderOnNextPostRender(requestKey: string, controller: AbortController, item: HTMLElement): void {
        this.#clearAbortController(requestKey, controller);
        if (item.isConnected) {
            this.#dependencies.retryPendingRender(item);
        }
    }

    #renderSettingsAreCurrent(settings: { isRichTextEnabled: boolean; codeRecognitionEnabled: boolean; isThinkingFeatureEnabled: boolean; isShowActivitiesEnabled: boolean; activityDurationDisplayMode: ChatActivityDurationDisplayMode }): boolean {
        return this.#dependencies.isRichTextEnabled() === settings.isRichTextEnabled && this.#dependencies.isCodeRecognitionEnabled() === settings.codeRecognitionEnabled && this.#dependencies.isThinkingFeatureEnabled() === settings.isThinkingFeatureEnabled && this.#dependencies.isShowActivitiesEnabled() === settings.isShowActivitiesEnabled && this.#dependencies.getActivityDurationDisplayMode() === settings.activityDurationDisplayMode;
    }

    renderInlineActivityDetailsAsync(inputArguments: InlineActivityDetailsRenderRequest): void {
        const callId = inputArguments.callId.trim();
        if (!callId) {
            clearInlineActivityDetailsPendingState(inputArguments.item);
            return;
        }
        const signature = inputArguments.signature.trim();
        if (!signature) {
            throw new Error('Inline activity details render requires a signature');
        }

        const conversationId = this.#dependencies.getCurrentConversationId();
        if (!conversationId) {
            clearInlineActivityDetailsPendingState(inputArguments.item);
            return;
        }
        const messageDomId = resolveMessageDomIdFromElement(inputArguments.item);
        if (!messageDomId) {
            clearInlineActivityDetailsPendingState(inputArguments.item);
            return;
        }
        const identity = {
            ...inputArguments.identity,
            conversationId,
            messageDomId
        };
        const requestKey = buildInlineActivityDetailsRequestKey({
            conversationId,
            messageDomId,
            expectedType: inputArguments.expectedType,
            callId,
            timelineSequenceIndex: identity.timelineSequenceIndex
        });
        const isRunningThinking = (): boolean => identity.expectedType === 'inline_thinking_activity' && inputArguments.item.classList.contains('inline-activity-status-running');
        const previous = this.#abortByRequestKey.get(requestKey) ?? null;
        if (previous !== null && previous.signature === signature && previous.item === inputArguments.item) {
            if (isRunningThinking() && previous.queuedRequest !== null) previous.queuedRequest = inputArguments;
            return;
        }
        if (previous !== null && previous.item === inputArguments.item && (isRunningThinking() || messageContainsShellOutputActivity(inputArguments.message, callId))) {
            previous.queuedRequest = inputArguments;
            return;
        }
        if (previous !== null) {
            previous.controller.abort();
            this.#shellOutputHydration.forget(requestKey);
            if (previous.item !== inputArguments.item) {
                clearInlineActivityDetailsPendingState(previous.item);
            }
        }
        const controller = new AbortController();
        this.#abortByRequestKey.set(requestKey, { controller, conversationId, signature, item: inputArguments.item, queuedRequest: null });

        const epoch = this.#dependencies.getWorkerRenderEpoch();
        const nowMs = serverEpochMs();
        const renderSettings = {
            isRichTextEnabled: this.#dependencies.isRichTextEnabled(),
            codeRecognitionEnabled: this.#dependencies.isCodeRecognitionEnabled(),
            isThinkingFeatureEnabled: this.#dependencies.isThinkingFeatureEnabled(),
            isShowActivitiesEnabled: this.#dependencies.isShowActivitiesEnabled(),
            activityDurationDisplayMode: this.#dependencies.getActivityDurationDisplayMode()
        };
        const messageSnapshot = deepClone(inputArguments.message);
        const messageRevision = resolveAssistantMessageRevisionNumberFromMessage(messageSnapshot);
        const context = { epoch, conversationId, messageDomId, messageRevision, stateSignature: `inline-details:${signature}` };
        const resolveOwnedMessage = (): ChatMessage | null => this.#resolveCurrentOwnedMessage(requestKey, controller, inputArguments.item, identity);
        const isCurrentContext = (message: ChatMessage, workerContext: RenderContext, acceptance: 'strict' | 'thinking-progress' | 'search-result'): boolean => {
            if (workerContext.epoch !== epoch || !this.#renderSettingsAreCurrent(renderSettings)) return false;
            if (!isWorkerRenderContextCurrent(this.#dependencies, { expected: workerContext, messageDomId, messageRevision, stateSignature: context.stateSignature, signal: controller.signal })) return false;
            const currentRevision = resolveAssistantMessageRevisionNumberFromMessage(message);
            const signatureCheck = { item: inputArguments.item, message, expectedType: identity.expectedType, callId, timelineSequenceIndex: identity.timelineSequenceIndex, signature };
            const detailsRevisionIsCurrent = currentRevision === messageRevision || (acceptance === 'search-result' && currentRevision > messageRevision && inlineToolDetailsSourceIsUnchanged(messageSnapshot, message, { ...identity, nowMs }));
            if (detailsRevisionIsCurrent && this.#hasCurrentDetailsSignature(signatureCheck, nowMs)) return true;
            const canShowThinkingProgress = acceptance === 'thinking-progress' && isRunningThinking() && currentRevision >= messageRevision;
            return canShowThinkingProgress && isInlineThinkingDetailsProgress(messageSnapshot, message, { ...identity, nowMs });
        };

        void hydrateInlineToolDetailsMessage({
            conversationId,
            message: messageSnapshot,
            expectedType: inputArguments.expectedType,
            callId,
            shellOutputHydration: this.#shellOutputHydration,
            shellOutputViewKey: requestKey,
            signal: controller.signal
        })
            .then((renderMessage) => {
                const currentMessage = resolveOwnedMessage();
                if (currentMessage === null || !isCurrentContext(currentMessage, context, 'thinking-progress')) {
                    throw createAbortError('Inline activity details render was superseded.');
                }
                return this.#dependencies.client.renderInlineDetailsFromMessage({
                    context,
                    ...renderSettings,
                    canonicalPlan: null,
                    isCurrentConversationExecuting: this.#dependencies.isConversationExecuting(conversationId),
                    nowMs,
                    expectedType: inputArguments.expectedType === 'inline_tool_activity' ? 'inline_tool_activity' : 'inline_thinking_activity',
                    callId,
                    timelineSequenceIndex: identity.timelineSequenceIndex,
                    message: renderMessage,
                    signal: controller.signal
                });
            })
            .then((result) => {
                if (controller.signal.aborted) {
                    this.#clearAbortController(requestKey, controller);
                    return;
                }
                if (!this.#isCurrentRequest(requestKey, controller)) {
                    return;
                }
                if (!inputArguments.item.isConnected) {
                    clearInlineActivityDetailsPendingState(inputArguments.item);
                    this.#clearAbortController(requestKey, controller);
                    return;
                }
                const currentMessage = resolveOwnedMessage();
                const acceptance = result.html.includes(WEB_SEARCH_FAVICON_IMAGE_CLASS) ? 'search-result' : 'thinking-progress';
                if (currentMessage === null || !isCurrentContext(currentMessage, result.context, acceptance)) {
                    this.#retryPendingRenderOnNextPostRender(requestKey, controller, inputArguments.item);
                    return;
                }

                this.#shellOutputHydration.prepareCommit(requestKey);
                commitInlineActivityDetailsRenderSuccess({
                    item: inputArguments.item,
                    signature,
                    html: result.html,
                    syntaxHighlighter: this.#dependencies.syntaxHighlighter,
                    postRenderEffects: this.#dependencies.postRenderEffects,
                    beforeOpen: () => {
                        this.#shellOutputHydration.bindOutputView(inputArguments.item, requestKey, () => {
                            resolveDirectInlineActivityDetailsRoot(inputArguments.item)?.removeAttribute(INLINE_ACTIVITY_DETAILS_SIGNATURE_ATTRIBUTE);
                            this.#dependencies.retryPendingRender(inputArguments.item);
                        });
                    }
                });
                this.#clearAbortController(requestKey, controller);
            })
            .catch((error) => {
                if (controller.signal.aborted) {
                    this.#clearAbortController(requestKey, controller);
                    return;
                }
                if (!this.#isCurrentRequest(requestKey, controller)) {
                    return;
                }
                const currentMessage = resolveOwnedMessage();
                if (currentMessage === null || !isCurrentContext(currentMessage, context, 'strict')) {
                    this.#retryPendingRenderOnNextPostRender(requestKey, controller, inputArguments.item);
                    return;
                }
                const runtimeError = ensureError(error);
                this.#clearAbortController(requestKey, controller);
                this.#dependencies.handleError(runtimeError, 'chat:inlineActivityDetailsRender');
                commitInlineActivityDetailsRenderFailure({ item: inputArguments.item, signature });
            })
            .finally(() => {
                const pending = this.#abortByRequestKey.get(requestKey);
                if (pending?.controller !== controller) return;
                this.#abortByRequestKey.delete(requestKey);
                if (!pending.item.isConnected) this.#shellOutputHydration.forget(requestKey);
                if (pending.queuedRequest !== null && pending.item.isConnected && (pending.item.getAttribute('data-collapsed') !== 'true' || isInlineActivityDetailsPending(pending.item))) this.renderInlineActivityDetailsAsync(pending.queuedRequest);
            });
    }

    cancelInlineActivityDetailsRender(inputArguments: InlineActivityDetailsCancelRequest): void {
        const conversationId = inputArguments.conversationId.trim();
        const messageDomId = inputArguments.messageDomId.trim();
        const callId = inputArguments.callId.trim();
        if (!conversationId || !messageDomId || !callId) {
            return;
        }
        const requestKey = buildInlineActivityDetailsRequestKey({ conversationId, messageDomId, expectedType: inputArguments.expectedType, callId, timelineSequenceIndex: inputArguments.timelineSequenceIndex });
        const clearReleasedOutputSignature = (released: HTMLElement | null): void => {
            if (released !== null) resolveDirectInlineActivityDetailsRoot(released)?.removeAttribute(INLINE_ACTIVITY_DETAILS_SIGNATURE_ATTRIBUTE);
        };
        const deferRelease = inputArguments.deferShellOutputRelease;
        const forgetAfterClose = deferRelease ? this.#shellOutputHydration.deferForget(requestKey) : null;
        if (deferRelease && forgetAfterClose !== null) deferRelease(() => clearReleasedOutputSignature(forgetAfterClose()));
        else clearReleasedOutputSignature(this.#shellOutputHydration.forget(requestKey));
        const pending = this.#abortByRequestKey.get(requestKey) ?? null;
        if (pending === null) {
            return;
        }
        pending.controller.abort();
        clearInlineActivityDetailsPendingState(pending.item);
        this.#abortByRequestKey.delete(requestKey);
    }
}

export { ChatMessageInlineActivityDetailsRenderer };
export type { ChatMessageInlineActivityDetailsRendererDependencies };
