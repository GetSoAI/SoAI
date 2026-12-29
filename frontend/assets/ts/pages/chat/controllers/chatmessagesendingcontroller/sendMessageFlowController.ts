/* SoAI - Composer send flow control [frontend/assets/ts/pages/chat/controllers/chatmessagesendingcontroller/sendMessageFlowController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ChatContentSegment } from '@features/chat/public.ts';
import type { ConversationExecutionRunResult } from '@core/chat/protocols.ts';
import { isAbortError, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ConversationSendLockManager, resolveSendLockKey } from '@pages/chat/controllers/chatmessagesendingcontroller/ConversationSendLockManager.ts';
import { QUEUED_SEND_ABORTED, QUEUED_SEND_SENT } from '@pages/chat/controllers/chatmessagesendingcontroller/constants.ts';
import { resolveComposerPayloadForSubmission, type ComposerPayload } from '@pages/chat/controllers/chatmessagesendingcontroller/effects.ts';
import { sendMessageWithResolvedPayload, type ConversationInputIntent, type PostAdmissionHook, type QueuedSendGuard } from '@pages/chat/controllers/chatmessagesendingcontroller/service.ts';
import type { ConversationInputComposerOutcome, MessageSendingHost, QueuedSendOutcome, SendMessageOptions } from '@pages/chat/controllers/chatmessagesendingcontroller/types.ts';

const runWithConversationSendLockIfIdle = async (inputArguments: { manager: ConversationSendLockManager; conversationId: string | null | undefined; task: () => Promise<void> }): Promise<ConversationExecutionRunResult> => {
    const lease = await inputArguments.manager.tryAcquireAfterModelSelection(resolveSendLockKey(inputArguments.conversationId));
    if (lease === null) {
        return { status: 'busy' };
    }
    try {
        await inputArguments.task();
        return { status: 'completed' };
    } finally {
        lease.release();
    }
};

const resolveComposerOutcome = (outcome: QueuedSendOutcome): ConversationInputComposerOutcome => {
    if (outcome.status === 'sent') return 'enqueued';
    if (outcome.status === 'aborted') return 'stale';
    if (outcome.reason === 'conversation-mismatch') return 'conversation-changed';
    if (outcome.reason === 'streaming') return 'not-admitted';
    return 'stale';
};

const resolveUnsentOutcome = (options: SendMessageOptions, unchangedOutcome: 'empty' | 'stale'): ConversationInputComposerOutcome => (options.composerScope?.isDraftCurrent() === false ? 'conversation-changed' : unchangedOutcome);

const sendMessageFromComposer = async (inputArguments: { host: MessageSendingHost; manager: ConversationSendLockManager; afterAdmission?: PostAdmissionHook | null } & SendMessageOptions): Promise<ConversationInputComposerOutcome> => {
    const host = inputArguments.host;
    const afterAdmission = inputArguments.afterAdmission ?? null;
    if (inputArguments.composerScope?.isDraftCurrent() === false) return 'conversation-changed';
    const initialSendLockKey = resolveSendLockKey(host.conversation.getCurrentConversation()?.id);
    const lease = await inputArguments.manager.tryAcquireAfterModelSelection(initialSendLockKey);
    if (lease === null) {
        return 'not-admitted';
    }

    try {
        if (inputArguments.composerScope?.isDraftCurrent() === false) return 'conversation-changed';
        const payload = await resolveComposerPayloadForSubmission(host);
        if (!payload) return resolveUnsentOutcome(inputArguments, 'empty');
        return resolveComposerOutcome(await sendMessageWithResolvedPayload({ host, lockLease: lease, initialSendLockKey, payload, applyComposerSideEffects: true, scrollToBottomOnSend: true, onEffectiveSendCommitted: inputArguments.onEffectiveSendCommitted, afterAdmission, composerScope: inputArguments.composerScope }));
    } finally {
        lease.release();
    }
};

const sendMessageFromPayload = async (inputArguments: { host: MessageSendingHost; manager: ConversationSendLockManager; payload: ComposerPayload; afterAdmission?: PostAdmissionHook | null }): Promise<void> => {
    const host = inputArguments.host;
    const afterAdmission = inputArguments.afterAdmission ?? null;
    const initialSendLockKey = resolveSendLockKey(host.conversation.getCurrentConversation()?.id);
    const lease = await inputArguments.manager.tryAcquireAfterModelSelection(initialSendLockKey);
    if (lease === null) {
        return;
    }

    try {
        await sendMessageWithResolvedPayload({ host, lockLease: lease, initialSendLockKey, payload: inputArguments.payload, applyComposerSideEffects: false, scrollToBottomOnSend: true, afterAdmission });
    } finally {
        lease.release();
    }
};

const sendQueuedTextMessage = async (inputArguments: { host: MessageSendingHost; manager: ConversationSendLockManager; text: string; attachmentContent: readonly ChatContentSegment[]; signal: AbortSignal; beforeSend: QueuedSendGuard; afterAdmission?: PostAdmissionHook | null }): Promise<QueuedSendOutcome> => {
    const host = inputArguments.host;
    const afterAdmission = inputArguments.afterAdmission ?? null;
    const messageText = typeof inputArguments.text === 'string' ? inputArguments.text.trim() : '';
    if (!messageText && inputArguments.attachmentContent.length === 0) {
        return QUEUED_SEND_SENT;
    }
    const initialSendLockKey = resolveSendLockKey(host.conversation.getCurrentConversation()?.id);
    const lease = await inputArguments.manager.acquire([initialSendLockKey], inputArguments.signal);
    try {
        if (inputArguments.signal.aborted) {
            return QUEUED_SEND_ABORTED;
        }
        return await sendMessageWithResolvedPayload({
            host,
            lockLease: lease,
            initialSendLockKey,
            payload: {
                messageText,
                sourceText: messageText,
                attachmentContent: [...inputArguments.attachmentContent],
                attachments: [],
                draftRevision: null
            },
            applyComposerSideEffects: false,
            beforeSend: inputArguments.beforeSend,
            afterAdmission,
            abortSignal: inputArguments.signal
        });
    } finally {
        lease.release();
    }
};

const sendConversationInputFromComposer = async (inputArguments: { host: MessageSendingHost; manager: ConversationSendLockManager; intent: ConversationInputIntent; signal?: AbortSignal | undefined; beforeSend?: QueuedSendGuard | undefined; onAdmissionStarted?: (() => void) | undefined; afterAdmission?: PostAdmissionHook | null } & SendMessageOptions): Promise<ConversationInputComposerOutcome> => {
    const host = inputArguments.host;
    if (inputArguments.composerScope?.isDraftCurrent() === false) return 'conversation-changed';
    const initialSendLockKey = resolveSendLockKey(host.conversation.getCurrentConversation()?.id);
    try {
        return await runWithAbortSignalScope([host.platform.getRuntimeAbortSignal(), inputArguments.signal], async (signal) => {
            const lease = await inputArguments.manager.acquire([initialSendLockKey], signal);
            try {
                if (inputArguments.composerScope?.isDraftCurrent() === false) return 'conversation-changed';
                const payload = await resolveComposerPayloadForSubmission(host, signal);
                if (!payload) return resolveUnsentOutcome(inputArguments, 'empty');
                const outcome = await sendMessageWithResolvedPayload({
                    host,
                    lockLease: lease,
                    initialSendLockKey,
                    payload,
                    applyComposerSideEffects: true,
                    inputIntent: inputArguments.intent,
                    ...(inputArguments.steeringTargetRequestId === undefined ? {} : { steeringTargetRequestId: inputArguments.steeringTargetRequestId }),
                    beforeSend: inputArguments.beforeSend,
                    onAdmissionStarted: inputArguments.onAdmissionStarted,
                    composerScope: inputArguments.composerScope,
                    onEffectiveSendCommitted: inputArguments.onEffectiveSendCommitted,
                    afterAdmission: inputArguments.afterAdmission ?? null,
                    abortSignal: signal
                });
                return resolveComposerOutcome(outcome);
            } finally {
                lease.release();
            }
        });
    } catch (error) {
        if (isAbortError(error)) return resolveUnsentOutcome(inputArguments, 'stale');
        throw error;
    }
};

export { runWithConversationSendLockIfIdle, sendConversationInputFromComposer, sendMessageFromComposer, sendMessageFromPayload, sendQueuedTextMessage };
