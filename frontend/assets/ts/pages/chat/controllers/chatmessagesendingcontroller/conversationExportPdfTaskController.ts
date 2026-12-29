/* SoAI - Conversation PDF export task lifecycle [frontend/assets/ts/pages/chat/controllers/chatmessagesendingcontroller/conversationExportPdfTaskController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeTaskResponse, type TaskResponse } from '@core/api/contracts/taskContracts.ts';
import { decodeSystemInfo } from '@core/api/contracts/systemContracts.ts';
import { downloadAuthenticatedResponse } from '@core/api/authenticatedDownload.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { signalAborted } from '@core/lifecycle/abortSignals.ts';
import { raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';
import { isJsonObject } from '@core/types/jsonValues.ts';
import { generateSecureId } from '@core/primitives/idGenerator.ts';
import { getWebUiUserCancellationReason } from '@core/tasks/cancellationReasons.ts';
import type { StreamActionResult } from '@core/realtime/streammanager/types.ts';
import { isCancelledTaskStatus, isTerminalTaskStatus } from '@core/tasks/operationPayloads.ts';
import { buildTerminalTaskPayload } from '@core/realtime/streammanager/actions/completion.ts';
import { requestWebSocketSnapshotRecord } from '@core/websocketclient/snapshotPayload.ts';
import type { ConversationPdfExportAcceptedResponse } from '@core/api/contracts/webuiChatOperationContracts.ts';
import { buildConversationExportCoverData } from '@features/chat/public.ts';
import { buildConversationPdfExportDocument } from '@pages/chat/controllers/chatmessagesendingcontroller/conversationExportPdfDocumentController.ts';
import { CONVERSATION_EXPORT_REQUEST_TIMEOUT_MS } from '@pages/chat/controllers/chatmessagesendingcontroller/constants.ts';
import type { Conversation, MessageSendingHost } from '@pages/chat/controllers/chatmessagesendingcontroller/types.ts';

const activeConversationPdfExports = new Set<string>();

const resolveTaskFailureMessage = (task: Pick<TaskResponse, 'errorType' | 'errorCode'>): string => {
    if (task.errorType === 'insufficient_disk_space' || task.errorCode === 507) {
        return i18n.t('common.errors.insufficientDiskSpace');
    }
    if (task.errorType === 'pdf_browser_unavailable') {
        return i18n.t('chat.export.pdf.error.browserUnavailable');
    }
    switch (task.errorCode) {
        case 409:
            return i18n.t('chat.export.pdf.error.conversationChanged');
        case 413:
            return i18n.t('chat.export.pdf.error.tooLarge');
        case 422:
            return i18n.t('chat.export.pdf.error.invalidRequest');
        case 504:
            return i18n.t('chat.export.pdf.error.timedOut');
        default:
            return i18n.t('chat.export.pdf.failed');
    }
};

const resolveSoaiVersion = async (signal: AbortSignal | null): Promise<string | null> => {
    try {
        const info = await requestWebSocketSnapshotRecord('system.info', null, signal === null ? {} : { signal });
        return decodeSystemInfo(info).soaiVersion;
    } catch (error) {
        errorHandler.debug('ConversationPdfExport', 'SoAI version lookup failed for the export cover', ensureError(error));
        return null;
    }
};

class PdfExportObservationError extends Error {
    constructor(readonly reason: 'timeout' | 'unavailable') {
        super('PDF export observation ended');
    }
}

const cancelPdfExportTask = async (task: StreamActionResult, taskId: string): Promise<void> => {
    try {
        await task.requestCancellation?.(getWebUiUserCancellationReason());
    } catch (error) {
        errorHandler.warn('ConversationPdfExport', 'Failed to cancel accepted PDF export task', ensureError(error), { context: { taskId } });
    }
};

const reconcilePdfExportTask = async (taskId: string, signal: AbortSignal | null) => {
    try {
        const snapshot = await requestWebSocketSnapshotRecord('tasks.by_id', { 'task_id': taskId }, signal === null ? {} : { signal });
        if (decodeTaskResponse(snapshot).taskId !== taskId) throw new Error('PDF export task snapshot identity mismatch');
        return buildTerminalTaskPayload(taskId, snapshot);
    } catch (error) {
        if (!signalAborted(signal)) {
            errorHandler.debug('ConversationPdfExport', 'PDF export task snapshot could not be reconciled', ensureError(error));
        }
        return null;
    }
};

const waitForPdfExportTask = async (host: MessageSendingHost, accepted: ConversationPdfExportAcceptedResponse, signal: AbortSignal | null): Promise<void> => {
    const { taskId, renderTimeoutMs } = accepted;
    const task = host.services.trackAcceptedTask(taskId, {
        operation: { type: 'conversation-pdf-export' },
        ...(renderTimeoutMs === undefined ? {} : { timeoutMs: renderTimeoutMs })
    });
    let outcome: Awaited<StreamActionResult['finished']>;
    let observationEnd: PdfExportObservationError['reason'] = 'unavailable';
    try {
        try {
            outcome = await (signal === null ? task.finished : raceWithAbortSignal(task.finished, signal));
        } catch (error) {
            const observedError = ensureError(error);
            observationEnd = observedError instanceof DOMException && observedError.name === 'TimeoutError' ? 'timeout' : 'unavailable';
            outcome = null;
        }
        if (!signalAborted(signal) && (!isJsonObject(outcome) || typeof outcome['status'] !== 'string' || !isTerminalTaskStatus(outcome['status']))) {
            outcome = await reconcilePdfExportTask(taskId, signal);
        }
        if (signalAborted(signal)) {
            await cancelPdfExportTask(task, taskId);
            throw new DOMException(i18n.t('chat.export.pdf.cancelled'), 'AbortError');
        }
        if (!isJsonObject(outcome) || typeof outcome['status'] !== 'string' || !isTerminalTaskStatus(outcome['status'])) {
            throw new PdfExportObservationError(observationEnd);
        }
        if (isCancelledTaskStatus(outcome['status'])) {
            throw new DOMException(i18n.t('chat.export.pdf.cancelled'), 'AbortError');
        }
        if (outcome['status'] !== 'completed') {
            throw new Error(
                resolveTaskFailureMessage({
                    errorType: typeof outcome['errorType'] === 'string' ? outcome['errorType'] : null,
                    errorCode: typeof outcome['errorCode'] === 'number' ? outcome['errorCode'] : null
                })
            );
        }
    } finally {
        task.close?.();
    }
};

const runExclusiveConversationPdfExport = async (host: MessageSendingHost, conversationId: string, action: () => Promise<void>): Promise<void> => {
    if (activeConversationPdfExports.has(conversationId)) {
        host.platform.feedback.show(i18n.t('chat.export.pdf.alreadyRunning'), 'info');
        return;
    }
    activeConversationPdfExports.add(conversationId);
    try {
        await action();
    } finally {
        activeConversationPdfExports.delete(conversationId);
    }
};

const startAndDownloadConversationPdfExport = async (host: MessageSendingHost, conversation: Conversation, title: string, exportedAt: Date, defaultModel: string | null, signal: AbortSignal | null): Promise<void> => {
    const coverData = buildConversationExportCoverData(conversation, {
        defaultModel,
        resolveModel: (modelId) => host.model.resolveModelDescriptor(modelId),
        exportedAt
    });
    const soaiVersion = await resolveSoaiVersion(signal);
    throwIfAborted(signal);
    const documentPayload = await buildConversationPdfExportDocument(host, {
        conversation,
        title,
        exportedAt,
        coverData,
        soaiVersion,
        signal
    });
    throwIfAborted(signal);
    const options = { signal: signal ?? undefined, timeoutMs: CONVERSATION_EXPORT_REQUEST_TIMEOUT_MS };
    const pdf = host.services.getChatApi().webui.chat.exportPdf;
    const fallbackFilename = `${generateSecureId({ prefix: `chat-${conversation.id}`, separator: '-' })}.pdf`;
    const accepted = await pdf.start(
        documentPayload.file,
        {
            sizeBytes: String(documentPayload.file.size),
            title,
            exportDate: documentPayload.exportDate,
            smallLogoDataUri: documentPayload.smallLogoDataUri,
            conversationId: conversation.id,
            ...(conversation.peopleSnapshot ? { peopleSnapshot: conversation.peopleSnapshot } : {}),
            expectedLastModifiedAtMs: String(conversation.updatedAt),
            coverHtml: documentPayload.coverHtml,
            coverSha256: documentPayload.coverSha256,
            footerNoteLabel: i18n.t('chat.export.pdf.exportedNote'),
            footerPagesLabel: i18n.t('chat.export.pdf.footerPages'),
            htmlSha256: documentPayload.htmlSha256
        },
        options
    );
    await waitForPdfExportTask(host, accepted, signal);
    throwIfAborted(signal, i18n.t('chat.export.pdf.cancelled'));
    const response = await pdf.download(accepted.taskId, options);
    await downloadAuthenticatedResponse(response, { filename: fallbackFilename, signal: options.signal });
};

export { PdfExportObservationError, resolveTaskFailureMessage, runExclusiveConversationPdfExport, startAndDownloadConversationPdfExport };
