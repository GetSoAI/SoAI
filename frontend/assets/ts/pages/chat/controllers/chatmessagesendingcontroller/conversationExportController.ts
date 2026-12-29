/* SoAI - Conversation export actions for chat message sending [frontend/assets/ts/pages/chat/controllers/chatmessagesendingcontroller/conversationExportController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { peopleThreadId } from '@core/chat/conversationIdentifier.ts';
import { getAuthManager } from '@core/auth/public.ts';
import { downloadFile } from '@core/primitives/download.ts';
import { withAbortableTimeout } from '@core/primitives/withAbortableTimeout.ts';

import { downloadAuthenticatedResponse } from '@core/api/authenticatedDownload.ts';
import { isAbortError, runWithAbortSignalScope, throwIfAborted } from '@core/errors/abort.ts';
import { ensureError, extractErrorCode } from '@core/errors/coerce.ts';
import { generateSecureId } from '@core/primitives/idGenerator.ts';
import { cloneStructured } from '@core/primitives/clone.ts';
import { createBusyDisabledToken, setBusyDisabledState } from '@core/ui/controls/busyDisabledState.ts';
import { endLoadingButton } from '@core/ui/loadingbuttons/service.ts';
import { i18n } from '@core/i18n/index.ts';
import { readPeopleExport, resolveConversationDisplayTitleFromConversation } from '@features/chat/public.ts';
import { notifyExportResult, resolveCurrentConversationSelection, resolveSelectedSendModel } from '@pages/chat/controllers/chatmessagesendingcontroller/effects.ts';
import { PdfExportObservationError, runExclusiveConversationPdfExport, startAndDownloadConversationPdfExport } from '@pages/chat/controllers/chatmessagesendingcontroller/conversationExportPdfTaskController.ts';
import { CONVERSATION_EXPORT_REQUEST_TIMEOUT_MS } from '@pages/chat/controllers/chatmessagesendingcontroller/constants.ts';
import type { ChatParameters, Conversation, MessageSendingHost } from '@pages/chat/controllers/chatmessagesendingcontroller/types.ts';
import { serializeChatParameters } from '@core/chat/parameters/chatRequestParameters.ts';

type ConversationExportRequest = {
    conversationId: string;
    thread: string | null;
    signal: AbortSignal | null;
    activeModel: string | null;
    parameters: ChatParameters;
};

const shouldAbortConversationExportForRunningState = (host: MessageSendingHost, request: ConversationExportRequest): boolean => {
    if (request.thread || !host.conversation.isConversationExecuting(request.conversationId)) return false;
    host.platform.feedback.show(i18n.t('chat.export.running'), 'info');
    return true;
};

const privateExportSnapshot = async (host: MessageSendingHost, thread: string, signal: AbortSignal | null): Promise<Conversation | null> => {
    const viewer = getAuthManager().getCurrentUser();
    if (!viewer) throw new Error('Private export requires a viewer.');
    await host.conversation.commitPendingDeletesForConversation(thread);
    throwIfAborted(signal);
    return withAbortableTimeout((deadline) => runWithAbortSignalScope([deadline, signal], (scope) => readPeopleExport(host.services.getChatApi().webui.chat.people, thread, viewer, scope)), { timeoutMs: CONVERSATION_EXPORT_REQUEST_TIMEOUT_MS, timeoutMessage: 'Private transcript export timed out.' });
};

const createConversationExportSnapshot = async (host: MessageSendingHost, request: ConversationExportRequest): Promise<Conversation | null> => {
    const { conversationId, thread } = request;
    if (thread) return privateExportSnapshot(host, thread, request.signal);
    const cached = host.conversation.getConversationById(conversationId);
    if (!cached) return null;
    await host.conversation.commitPendingDeletesForConversation(cached);
    throwIfAborted(request.signal);
    const current = host.conversation.getConversationById(conversationId);
    if (!current) return null;
    const conversation = host.services.getConversationManager().isConversationPersisted(conversationId) ? await host.services.getStorageManager().readConversationSnapshot(conversationId, request.signal ?? undefined) : current;
    return conversation === null ? null : cloneStructured(conversation);
};

const resolveConversationMessageCountForExport = (conversation: Conversation | null): number | null => {
    if (conversation === null) {
        return null;
    }
    if (conversation.history) {
        return conversation.history.totalCount;
    }
    return Math.max(conversation.messageCount ?? 0, conversation.messages.length);
};

const exportConversationJson = async (host: MessageSendingHost, request: ConversationExportRequest): Promise<void> => {
    if (shouldAbortConversationExportForRunningState(host, request)) {
        return;
    }
    const { conversationId, thread } = request;
    const filename = `${generateSecureId({ prefix: `chat-${thread ?? conversationId}`, separator: '-' })}.json`;
    if (thread) {
        const conversation = await privateExportSnapshot(host, thread, request.signal);
        if (!conversation) {
            notifyExportResult(host, false);
            return;
        }
        const { id, title, createdAt, updatedAt, messages } = conversation;
        const people = host.services.getChatApi().webui.chat.people;
        const records = messages.map((message) => ({
            id: message.id,
            role: message.role,
            authorId: message.messagingSenderId,
            author: message.messagingSenderDisplayName,
            timestamp: message.timestamp,
            content: message.content,
            deletedAt: message.participant?.deletedAt,
            attachments: message.participant?.files.map((file) => ({ id: file.id, name: file.name, sizeBytes: file.size, url: people.attachment(id, file.id) })) ?? []
        }));
        downloadFile(JSON.stringify({ id, title, createdAt, updatedAt, messages: records }), filename);
        notifyExportResult(host, true);
        return;
    }
    const conversation = host.conversation.getConversationById(conversationId);
    const messageCount = resolveConversationMessageCountForExport(conversation);
    if (messageCount === 0) {
        notifyExportResult(host, false);
        return;
    }
    if (conversation !== null) {
        await host.conversation.commitPendingDeletesForConversation(conversation);
    }
    const signal = request.signal ?? undefined;
    throwIfAborted(signal);
    if (shouldAbortConversationExportForRunningState(host, request)) {
        return;
    }
    const response = await host.services.getChatApi().webui.chat.exportJson.download(conversationId, { activeModel: request.activeModel, parameters: serializeChatParameters(request.parameters) }, { signal, timeoutMs: CONVERSATION_EXPORT_REQUEST_TIMEOUT_MS });
    await downloadAuthenticatedResponse(response, { filename, signal });
    notifyExportResult(host, true);
};

const exportConversationJsonAfterPdfFailure = async (host: MessageSendingHost, request: ConversationExportRequest, error: Error): Promise<void> => {
    throwIfAborted(request.signal);
    if (isAbortError(error)) {
        throw error;
    }
    host.platform.handleError(error, i18n.t('chat.export.pdf.title'), { notify: true });
    host.platform.feedback.show(i18n.t('chat.export.partialPdfJsonFallback'), 'info');
    await exportConversationJson(host, request);
};

const resolveConversationPdfExportError = (error: Error): Error => {
    if (extractErrorCode(error) === 'pdf_browser_unavailable') {
        return new Error(i18n.t('chat.export.pdf.error.browserUnavailable'), { cause: error });
    }
    return error;
};

const exportConversationPdf = async (host: MessageSendingHost, request: ConversationExportRequest): Promise<void> => {
    if (shouldAbortConversationExportForRunningState(host, request)) {
        return;
    }
    const conversation = await createConversationExportSnapshot(host, request);
    throwIfAborted(request.signal);
    if (shouldAbortConversationExportForRunningState(host, request)) {
        return;
    }
    if (!conversation?.messages.length) {
        notifyExportResult(host, false);
        return;
    }
    try {
        await runExclusiveConversationPdfExport(host, conversation.id, async () => {
            const title = resolveConversationDisplayTitleFromConversation(conversation, i18n.t('chat.conversation.untitled'));
            await startAndDownloadConversationPdfExport(host, conversation, title, new Date(), request.activeModel ?? conversation.modelSettings.model, request.signal);
            notifyExportResult(host, true);
        });
    } catch (error) {
        if (error instanceof PdfExportObservationError) {
            const message = error.reason === 'timeout' ? i18n.t('chat.export.pdf.error.observationTimedOut') : i18n.t('chat.export.pdf.error.observationUnavailable');
            host.platform.feedback.show(message, 'warning');
            return;
        }
        await exportConversationJsonAfterPdfFailure(host, request, resolveConversationPdfExportError(ensureError(error)));
    }
};

const exportConversation = (host: MessageSendingHost, lifetime: AbortSignal, conversationId: string | null, selected?: readonly string[]): void => {
    const buttons = conversationId === null ? host.platform.pageDom.query('.export-btn').filter((item): item is HTMLButtonElement => item instanceof HTMLButtonElement) : [];
    if (buttons.some((button) => button.getAttribute('aria-busy') === 'true')) return;
    const keys = selected ?? [conversationId ?? resolveCurrentConversationSelection(host)?.conversationId];
    const parameters = cloneStructured(host.model.getParameters());
    const pdf = parameters.conversationPdfExportEnabled === true;
    const activeModel = conversationId === null && !selected ? resolveSelectedSendModel(host) : null;
    const tokens = buttons.map((button) => ({
        button,
        token: setBusyDisabledState(button, { isBusy: true, createToken: createBusyDisabledToken, spinner: 'overlay' })
    }));
    void runWithAbortSignalScope([host.platform.getRuntimeAbortSignal(), lifetime], (signal) =>
        host.platform.runWithBoundary(pdf ? 'chat:exportConversationPdf' : 'chat:exportConversationJson', async () => {
            for (const key of keys) {
                throwIfAborted(signal);
                if (!key) {
                    notifyExportResult(host, false);
                    continue;
                }
                const request = { conversationId: key, thread: peopleThreadId(key), activeModel, parameters, signal };
                if (pdf) await exportConversationPdf(host, request);
                else await exportConversationJson(host, request);
            }
        })
    )
        .finally(() => {
            for (const { button, token } of tokens) endLoadingButton(button, token);
            if (!lifetime.aborted) host.presentation.updateExportButtonVisibility();
        })
        .catch((error) => {
            const runtimeError = ensureError(error);
            if (!isAbortError(runtimeError)) host.platform.handleError(runtimeError, i18n.t('chat.export.pdf.title'), { notify: true });
        });
};

export { exportConversation, resolveConversationPdfExportError };
