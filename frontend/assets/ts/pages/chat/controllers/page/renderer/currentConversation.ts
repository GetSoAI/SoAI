/* SoAI - Chat page current conversation [frontend/assets/ts/pages/chat/controllers/page/renderer/currentConversation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { analyzeConversationProjection, CHAT_SELECTORS, resolveRenderableConversationEntries, type ActiveComparisonRun, type ConversationRenderEntry } from '@features/chat/public.ts';
import type { ChatConversationRenderOptions, ChatConversationRenderOutcome } from '@pages/chat/controllers/chatpage/conversations/contracts.ts';
import type { ChatCurrentConversationRenderDependencies } from '@pages/chat/controllers/page/renderer/contracts.ts';
import { readInitialPreviewLoad, renderCurrentConversationMessageState } from '@pages/chat/controllers/page/renderer/currentConversationMessageController.ts';
import { clearStaleCurrentConversationStatusNodes } from '@pages/chat/controllers/page/dom/emptyState.ts';
import { finalizeCurrentConversationUi, renderCurrentConversationStatusState, resolveCurrentConversationKey } from '@pages/chat/controllers/page/renderer/currentConversationStateController.ts';
import { resolveSelectedConversationViewState } from '@pages/chat/controllers/page/renderer/selectedConversationState.ts';

const renderCurrentConversationView = async (host: ChatCurrentConversationRenderDependencies, options: ChatConversationRenderOptions = {}): Promise<ChatConversationRenderOutcome> => {
    const renderToken = host.taskScope.concurrency.beginRenderSequence('conversation-current');
    const container = host.pageDom.optional(CHAT_SELECTORS.MESSAGES_CONTAINER);
    if (!container) {
        return 'not-rendered';
    }
    let contentUpdated = false;
    const conversation = host.conversationView.current();
    const conversationKey = resolveCurrentConversationKey(host, conversation);
    const messages = conversation?.messages;
    const messageCount = messages?.length;
    const history = conversation?.history;
    const activation = host.taskScope.concurrency.captureConversationActivationSnapshot();
    const listenerSignal = host.pageLifecycle.listenersController?.signal;
    const isCurrent = (): boolean => {
        const current = host.conversationView.current();
        return (options.canCommit?.() ?? true) && !listenerSignal?.aborted && host.taskScope.concurrency.isConversationActivationSnapshotLive(activation) && host.taskScope.concurrency.isRenderSequenceCurrent('conversation-current', renderToken) && resolveCurrentConversationKey(host, current) === conversationKey && current?.messages === messages && current?.messages.length === messageCount && current?.history === history;
    };
    const previousCache = host.viewState.conversationRenderCache;
    const isCurrentStreaming = Boolean(conversationKey) ? host.conversationView.isStreaming(conversationKey) : false;
    const activeComparisonRun: ActiveComparisonRun | null = conversationKey ? host.conversationView.activeComparisonRun(conversationKey) : null;
    const streamingController = host.turnRuntime.hasStreaming() ? host.turnRuntime.requireStreaming() : null;
    const activeStreamIdentity = conversationKey && streamingController ? streamingController.getStreamIdentity(conversationKey) : null;
    const renderAnalysis = analyzeConversationProjection(conversation, {
        isCurrentStreaming,
        activeComparisonRun,
        activeStreamIdentity,
        resolveMessageDeletionState: (messageDomId) => host.conversationRuntime.requireMessages().resolveMessageDeletionState(conversation, messageDomId),
        resolveTerminalRenderState: (conversationId, message) => streamingController?.resolveTerminalRenderState(conversationId, message) ?? 'none'
    });
    const activeVariantIndexByAssistantTurnTimestamp = host.modelSession.syncComparisonSelection(renderAnalysis);
    const messageEntries = resolveRenderableConversationEntries(renderAnalysis, { activeVariantIndexByAssistantTurnTimestamp });
    const inputs = host.turnRuntime.optionalConversationInputs();
    const failures = inputs?.getQueueRead(conversationKey)?.failures ?? [];
    const renderEntries: ConversationRenderEntry[] = messageEntries.map((entry) => {
        if (entry.type !== 'message' || entry.message.role !== 'user') return entry;
        const messageId = Number(entry.message.id);
        const failure = failures.find((candidate) => candidate.materializedMessageId === messageId || (candidate.materializedMessageId === undefined && candidate.inputId === entry.message.soaiConversationInputId));
        if (!failure || inputs?.hasActiveMessageInput(conversationKey, messageId)) return entry;
        return { ...entry, presentation: { ...entry.presentation, inputFailure: failure } };
    });
    for (const failure of [...failures].reverse()) {
        if (failure.materializedMessageId !== null && (failure.materializedMessageId !== undefined || messageEntries.some((entry) => entry.type === 'message' && entry.message.soaiConversationInputId === failure.inputId))) continue;
        const following = renderEntries.findIndex((entry) => {
            if (entry.type === 'inputFailure') return entry.failure.terminalAtMs > failure.terminalAtMs;
            const timestamp = entry.type === 'message' ? entry.message.timestamp : entry.assistantTurnTimestamp;
            return timestamp !== undefined && timestamp > failure.terminalAtMs;
        });
        if (following === 0 && history?.hasOlder) continue;
        renderEntries.splice(following < 0 ? renderEntries.length : following, 0, { type: 'inputFailure', domId: `input-failure:${failure.inputId}`, failure });
    }
    const selectedConversationState = resolveSelectedConversationViewState(host, conversation, Math.max(renderAnalysis.logicalMessageCount, renderEntries.length), isCurrentStreaming, conversationKey);
    const showEmptyState = selectedConversationState === 'empty';
    const showLoadingState = selectedConversationState === 'loading';
    const showErrorState = selectedConversationState === 'error';
    const first = renderEntries[0];
    const firstSend = previousCache?.viewState === 'empty' && previousCache.conversationKey === conversationKey && first?.type === 'message' && first.presentation.normalizedRole === 'user';
    const showEarlierMessagesLoading = selectedConversationState === 'messages' && conversation?.history?.backgroundStatus === 'loading' && conversation.history.backgroundDirection === 'before' && conversation.history.hasOlder;
    const showNewerMessagesLoading = selectedConversationState === 'messages' && conversation?.history?.backgroundStatus === 'loading' && conversation.history.backgroundDirection === 'after' && conversation.history.hasNewer;
    if (selectedConversationState === 'messages' && !firstSend && isCurrent() && clearStaleCurrentConversationStatusNodes(container)) {
        host.emptyState.dispose();
    }
    if (showEmptyState || showLoadingState || showErrorState) {
        if (isCurrent()) {
            contentUpdated = renderCurrentConversationStatusState(host, {
                container,
                previousCache,
                selectedConversationState,
                conversationKey
            });
        }
    } else if (isCurrent()) {
        const messageRenderState = await renderCurrentConversationMessageState({
            host,
            container,
            previousCache,
            conversationKey,
            renderEntries,
            firstSend,
            isCurrentStreaming,
            showEarlierMessagesLoading,
            showNewerMessagesLoading,
            isCurrent,
            activationSignal: activation.signal,
            viewportStabilityScope: options.viewportStabilityScope ?? 'transaction',
            history
        });
        if (messageRenderState === 'superseded' || !isCurrent()) return 'superseded';
        const previewLoad = readInitialPreviewLoad(container);
        if (previewLoad !== undefined) {
            await previewLoad;
            if (!isCurrent()) return 'superseded';
        }
        if (messageRenderState === 'unchanged') {
            if (!isCurrent()) {
                return 'superseded';
            }
            finalizeCurrentConversationUi(host, {
                container,
                conversation,
                conversationKey,
                contentUpdated: false,
                messagesCommitted: true
            });
            return 'messages-unchanged';
        }
        contentUpdated = true;
    }
    if (!isCurrent()) {
        return 'superseded';
    }
    finalizeCurrentConversationUi(host, {
        container,
        conversation,
        conversationKey,
        contentUpdated,
        messagesCommitted: selectedConversationState === 'messages'
    });
    return 'dom-reconciled';
};
export { renderCurrentConversationView };
