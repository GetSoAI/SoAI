/* SoAI - Attachment dialog draft selection and removal [frontend/assets/ts/pages/chat/controllers/modals/chatattach/chatDraftActionController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { knowledgeSummaryMatchesIngestion, resolveChatAttachmentDraftSource, type ChatAttachment } from '@features/chat/public.ts';
import type { ChatAttachDraftCounts, ChatAttachDraftRemovalSource } from '@pages/chat/controllers/actionhandlers/core/contracts.ts';
import type { ChatActionHandlerDependencies } from '@pages/chat/controllers/chatpage/construction/contracts.ts';

export const currentDraftAttachments = (page: ChatActionHandlerDependencies): readonly ChatAttachment[] => {
    const recipient = page.state.conversationState.peopleSession;
    if (!recipient) return page.runtime.composerSurface.requireAttachments().getAttachments();
    return recipient.composer.files.map((file) => ({ id: file.id, file: null, name: file.name ?? i18n.t('chat.attachments.unavailableReupload'), size: file.size ?? 0, type: '', isImage: false, parseStatus: file.name ? 'ready' : 'error' }));
};

export const resolveChatAttachDraftCounts = (page: ChatActionHandlerDependencies): ChatAttachDraftCounts => {
    const counts: ChatAttachDraftCounts = { upload: 0, camera: 0, browse: 0, soaiLink: 0, knowledge: 0 };
    for (const attachment of currentDraftAttachments(page)) {
        counts[resolveChatAttachmentDraftSource(attachment)] += 1;
    }
    if (page.state.conversationState.peopleSession) return counts;
    const knowledgeDrafts = page.sessions.messageSending.rag.currentKnowledgeDrafts();
    counts.knowledge = knowledgeDrafts.length;
    const ingestion = page.sessions.messageSending.rag.currentStatus();
    const ingestionIsVisible = ingestion !== null && (ingestion.state === 'running' || ingestion.state === 'paused' || ingestion.state === 'submitted');
    if (ingestionIsVisible && !knowledgeDrafts.some((summary) => knowledgeSummaryMatchesIngestion(summary, ingestion))) {
        counts.knowledge += 1;
    }
    return counts;
};

export const removeDraftAttachments = async (page: ChatActionHandlerDependencies, source: ChatAttachDraftRemovalSource): Promise<void> => {
    const recipient = page.state.conversationState.peopleSession;
    if (recipient) {
        if (source === 'upload') for (const file of recipient.composer.files) await recipient.composer.transfer([], file.id);
        return;
    }
    const attachmentIds = page.runtime.composerSurface
        .requireAttachments()
        .getAttachments()
        .filter((attachment) => source !== 'knowledge' && resolveChatAttachmentDraftSource(attachment) === source)
        .map((attachment) => attachment.id);
    const knowledgeAttachmentIds = new Set(source === 'knowledge' ? page.sessions.messageSending.rag.currentKnowledgeDrafts().map((summary) => summary.knowledgeAttachmentId) : []);
    const ingestion = source === 'knowledge' ? page.sessions.messageSending.rag.currentStatus() : null;
    const failures: Error[] = [];
    if (ingestion !== null && (ingestion.state === 'running' || ingestion.state === 'paused' || ingestion.state === 'submitted')) {
        try {
            await page.sessions.messageSending.rag.cancelCurrent();
            const cancelledSummary = page.sessions.messageSending.rag.currentKnowledgeDrafts().find((summary) => knowledgeSummaryMatchesIngestion(summary, ingestion));
            if (cancelledSummary !== undefined) knowledgeAttachmentIds.add(cancelledSummary.knowledgeAttachmentId);
        } catch (error) {
            failures.push(ensureError(error));
        }
    }
    const operations: Promise<void>[] = [...attachmentIds.map((attachmentId) => page.sessions.messageSending.removeAttachedFile(attachmentId)), ...Array.from(knowledgeAttachmentIds, (knowledgeAttachmentId) => page.sessions.messageSending.removeDraftKnowledgeAttachment(knowledgeAttachmentId))];
    const results = await Promise.allSettled(operations);
    for (const result of results) {
        if (result.status === 'rejected') failures.push(ensureError(result.reason));
    }
    if (failures.length > 0) {
        throw new AggregateError(failures, 'One or more draft attachments could not be removed.');
    }
};
