/* SoAI - Chat page composer primary action controller [frontend/assets/ts/pages/chat/controllers/actionhandlers/core/composerPrimaryActionController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isAbortError } from '@core/errors/abort.ts';
import { sleepMsAbortable } from '@core/primitives/sleepMsAbortable.ts';
import { monotonicMs } from '@core/time/clock.ts';
import { i18n } from '@core/i18n/index.ts';
import { beginLoadingButtonWithClear } from '@core/ui/loadingbuttons/service.ts';
import { normalizeConversationId, type ChatComposerActionMode, type ChatTurnAdmissionSnapshot } from '@features/chat/public.ts';
import { collapseSidebarIfNarrowViewport, isCurrentConversationExecuting, runCollapsedUiTask, submitWithFailureReport } from '@pages/chat/controllers/actionhandlers/core/effects.ts';
import type { ChatComposerActionPort, ChatConversationActionPort, ChatExecutionActionPort, ChatSharedActionPort } from '@pages/chat/controllers/actionhandlers/core/contracts.ts';

import type { ConversationInputComposerOutcome, SendMessageOptions } from '@pages/chat/controllers/chatmessagesendingcontroller/types.ts';

interface ChatComposerPrimaryActionHost {
    composer: ChatComposerActionPort;
    conversation: ChatConversationActionPort;
    execution: ChatExecutionActionPort;
    shared: Pick<ChatSharedActionPort, 'feedback'>;
}

type ComposerExecutionIntent = 'send' | 'stop' | 'queue' | 'steer' | 'resume' | 'blocked';

const HANDOFF_STOP_WAIT_MS = 10_000;
const HANDOFF_STOP_POLL_MS = 50;
const handoffStopConversationIds = new Set<string>();

const resolveComposerPrimaryIntent = (inputArguments: { admission: ChatTurnAdmissionSnapshot | null; isStreaming: boolean; actionMode: ChatComposerActionMode }): ComposerExecutionIntent => {
    if (inputArguments.actionMode === 'stop') {
        return inputArguments.admission?.canStop === true ? 'stop' : 'blocked';
    }
    if (inputArguments.actionMode === 'queue') {
        return inputArguments.admission?.canQueuePrompt === true ? 'queue' : 'send';
    }
    if (inputArguments.actionMode === 'resume') {
        return inputArguments.isStreaming ? 'blocked' : 'resume';
    }
    if (inputArguments.actionMode === 'steer' && inputArguments.admission?.canSteerPrompt === true) {
        return 'steer';
    }
    if (inputArguments.actionMode === 'steer') {
        return inputArguments.admission?.canQueuePrompt === true ? 'queue' : 'send';
    }
    if (!inputArguments.isStreaming) {
        return 'send';
    }
    if (inputArguments.admission?.canSteerPrompt === true) {
        return 'steer';
    }
    if (inputArguments.admission?.canQueuePrompt === true) {
        return 'queue';
    }
    return 'send';
};

const resolveSendMessageOperationId = (host: ChatComposerPrimaryActionHost): string => {
    const conversationId = normalizeConversationId(host.conversation.currentId());
    if (!conversationId) {
        return 'chat:sendMessage:new';
    }
    return `chat:sendMessage:${conversationId}`;
};

const createComposerPrimaryLoadingClear = (actionElement: HTMLElement | null | undefined): (() => void) | null => {
    return actionElement instanceof HTMLButtonElement ? beginLoadingButtonWithClear(actionElement) : null;
};

const stopStreamingForAdmission = (host: ChatComposerPrimaryActionHost, admission: ChatTurnAdmissionSnapshot): void => {
    const requestId = admission.activeStreamIdentity?.requestId;
    host.composer.noteUserStop(admission.conversationId, requestId ?? null);
    host.execution.stop({
        ...(requestId === undefined ? {} : { expectedRequestId: requestId }),
        forcePendingSteers: true
    });
};

const stopNextTurnAfterHandoff = async (host: ChatComposerPrimaryActionHost, conversationId: string): Promise<void> => {
    if (handoffStopConversationIds.has(conversationId)) return;
    handoffStopConversationIds.add(conversationId);
    const pollController = new AbortController();
    try {
        const deadline = monotonicMs() + HANDOFF_STOP_WAIT_MS;
        while (monotonicMs() < deadline) {
            if (normalizeConversationId(host.conversation.currentId()) !== conversationId || host.composer.resolvePrimaryActionMode() !== 'stop') return;
            const admission = host.execution.admission(conversationId);
            if (admission.canStop) {
                stopStreamingForAdmission(host, admission);
                return;
            }
            if (admission.phase === 'stopping') return;
            await sleepMsAbortable(pollController.signal, HANDOFF_STOP_POLL_MS);
        }
    } finally {
        pollController.abort();
        handoffStopConversationIds.delete(conversationId);
    }
};

const submitComposerDraft = async (host: ChatComposerPrimaryActionHost, submit: () => Promise<ConversationInputComposerOutcome | null>): Promise<void> => {
    await submitWithFailureReport(host, async () => {
        if ((await submit()) === 'conversation-changed') host.shared.feedback.show(i18n.t('chat.errors.messageChangedBeforeSend'), 'warning', 6000);
    });
};

const executeSyncedComposerPrimaryAction = async (host: ChatComposerPrimaryActionHost, conversationId: string, actionMode: ChatComposerActionMode, options: SendMessageOptions, fromTab: boolean): Promise<ConversationInputComposerOutcome | null> => {
    const submitsDraft = fromTab || actionMode !== 'resume';
    const isSubmissionCurrent = (): boolean => (submitsDraft ? options.composerScope?.isDraftCurrent() === true : options.composerScope?.isCurrent() === true);
    const supersededOutcome = submitsDraft ? 'conversation-changed' : null;
    if (!isSubmissionCurrent()) return supersededOutcome;
    const admission = await host.execution.syncAdmission(conversationId).catch((error: Error) => {
        if (isAbortError(error) && !isSubmissionCurrent()) return null;
        throw error;
    });
    if (admission === null || !isSubmissionCurrent()) return supersededOutcome;
    const isStreaming = admission.localUiActive || admission.backendActive;
    const intent = fromTab
        ? admission.canQueuePrompt || admission.canSteerPrompt
            ? 'queue'
            : 'send'
        : resolveComposerPrimaryIntent({
              admission,
              isStreaming,
              actionMode
          });
    if (!fromTab && isCurrentConversationExecuting(host) && !isStreaming && intent !== 'queue') {
        return null;
    }
    if (intent === 'blocked') {
        return null;
    }
    if (intent === 'stop') {
        stopStreamingForAdmission(host, admission);
        return null;
    }
    if (intent === 'resume') {
        await host.composer.resumeConversationInputs(conversationId);
        return null;
    }
    if (intent === 'queue') {
        const outcome = await host.execution.queue('queued', options);
        if (outcome !== 'not-admitted') return outcome;
        return isSubmissionCurrent() ? await host.execution.send(options) : supersededOutcome;
    }
    if (intent === 'steer') return await host.execution.steer(options);
    return await host.execution.send(options);
};

const executeComposerPrimaryAction = (host: ChatComposerPrimaryActionHost, actionElement: HTMLElement | null = null, forceStop = false, fromTab = false): void => {
    const conversationId = normalizeConversationId(host.conversation.currentId());
    const actionMode = forceStop ? 'stop' : host.composer.resolvePrimaryActionMode();
    const cachedAdmission = conversationId ? host.execution.admission(conversationId) : null;
    if (conversationId && actionMode === 'stop' && !fromTab) {
        if (cachedAdmission?.canStop !== true) {
            if (host.composer.canStopHandoff()) {
                host.execution.run(`chat:stopStreaming:${conversationId}:handoff`, () => stopNextTurnAfterHandoff(host, conversationId));
            }
            return;
        }
        const requestId = cachedAdmission.activeStreamIdentity?.requestId ?? 'pending';
        host.execution.run(`chat:stopStreaming:${conversationId}:${requestId}`, () => {
            stopStreamingForAdmission(host, cachedAdmission);
        });
        collapseSidebarIfNarrowViewport(host);
        return;
    }
    const composerScope = host.execution.captureComposerSendScope(conversationId || null);
    const clearLoading = createComposerPrimaryLoadingClear(actionElement);
    const options: SendMessageOptions = { composerScope, onEffectiveSendCommitted: clearLoading ?? undefined, steeringTargetRequestId: cachedAdmission?.activeStreamIdentity?.requestId ?? null };
    if (!conversationId) {
        runCollapsedUiTask(host, resolveSendMessageOperationId(host), async () => {
            try {
                await submitComposerDraft(host, () => host.execution.send(options));
            } finally {
                clearLoading?.();
            }
        });
        return;
    }
    const operationId = fromTab ? 'chat:submitChatInputTab' : actionMode === 'stop' ? 'chat:stopStreaming' : actionMode === 'queue' ? 'chat:queueConversationInput' : actionMode === 'steer' ? 'chat:steerActiveStream' : actionMode === 'resume' ? 'chat:resumeConversationInputs' : resolveSendMessageOperationId(host);
    const submit = async (): Promise<void> => {
        try {
            await submitComposerDraft(host, () => executeSyncedComposerPrimaryAction(host, conversationId, actionMode, options, fromTab));
        } finally {
            clearLoading?.();
        }
    };
    if (fromTab) host.execution.run(operationId, submit);
    else runCollapsedUiTask(host, operationId, submit);
};

export { executeComposerPrimaryAction };
