/* SoAI - Chat physical attachment status [frontend/assets/ts/features/chat/attachments/attachmentPhysicalLifecycle.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError, isNetworkError } from '@core/apiError.ts';
import type { ConversationDraftResponse } from '@core/api/contracts/chatQueueDraftContracts.ts';
import type { PhysicalAttachmentResponse } from '@core/api/contracts/webuiAttachmentContracts.ts';
import { startPollingLoop, type PollingLoopHandle } from '@core/concurrency/pollingLoop.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { normalizeOperationError } from '@core/errors/operationFailure.ts';
import { i18n } from '@core/i18n/index.ts';
import type { ModuleLogger } from '@core/moduleContext.ts';
import { decodePhysicalAttachmentRecord, type ConversationAttachmentChangedEvent, type PhysicalAttachmentPayload } from '@core/realtime/eventcontracts/attachmentContracts.ts';
import { monotonicMs } from '@core/time/clock.ts';
import type { ChatAttachment } from '@features/chat/ChatTypes.ts';
import { applyPhysicalAttachmentPayloadToChatAttachment, mapPhysicalAttachmentResponse } from '@features/chat/attachments/physicalAttachmentPayload.ts';

type ChatAttachmentFailureReporter = (error: Error, title: string, message: string) => void;
type LoadPhysicalAttachmentStatus = (conversationId: string, attachmentId: string, signal: AbortSignal) => Promise<PhysicalAttachmentResponse>;
type LoadAttachmentDraft = (conversationId: string, signal: AbortSignal) => Promise<ConversationDraftResponse>;
type AttachmentStatusReadOutcome = { type: 'settled' | 'unconfirmed' } | { type: 'retry'; error: Error };

interface PhysicalAttachmentStatusDependencies {
    getAttachments: () => readonly ChatAttachment[];
    loadStatus: LoadPhysicalAttachmentStatus | null;
    loadDraft?: LoadAttachmentDraft | null;
    errorHandler: ChatAttachmentFailureReporter;
    logger: ModuleLogger;
    syncUi: () => void;
}

const POLLING_LABEL = 'chat-physical-attachment-status';
const POLLING_INTERVAL_MS = 2000;
const POLLING_WINDOW_MS = 300_000;
const POLLING_MAX_INTERVAL_MS = 60_000;
const MAX_PARALLEL_STATUS_READS = 4;
const MAX_UPLOAD_RECOVERY_READS = 4;

const pendingStatus = (attachment: ChatAttachment): boolean => attachment.state === 'staged' && attachment.parseState === 'pending' && attachment.attachmentId !== undefined;
const unconfirmedUpload = (attachment: ChatAttachment): boolean => attachment.uploadAcceptanceUnconfirmed === true && attachment.attachmentId === undefined;

class PhysicalAttachmentStatus {
    readonly #dependencies: PhysicalAttachmentStatusDependencies;
    readonly #lastStatusRead = new WeakMap<ChatAttachment, number>();
    readonly #uploadRecoveryReads = new WeakMap<ChatAttachment, number>();
    #polling: PollingLoopHandle | null = null;

    constructor(dependencies: PhysicalAttachmentStatusDependencies) {
        this.#dependencies = dependencies;
    }

    stop(): void {
        const polling = this.#polling;
        this.#polling = null;
        polling?.stop();
    }

    refresh(): void {
        this.stop();
        this.sync();
    }

    trackUnconfirmedUpload(attachment: ChatAttachment, error: Error): boolean {
        const refusedForDiskSpace = normalizeOperationError(error)?.isInsufficientDiskSpace === true;
        if (!this.#dependencies.loadDraft || refusedForDiskSpace || !(isNetworkError(error) || (error instanceof APIError && error.status >= 500))) return false;
        attachment.uploadAcceptanceUnconfirmed = true;
        attachment.statusCheckUnavailable = true;
        attachment.parseStatus = 'error';
        attachment.parseError = error.message;
        return true;
    }

    #hasWork(): boolean {
        return this.#dependencies.getAttachments().some((attachment) => (this.#dependencies.loadStatus !== null && pendingStatus(attachment)) || (this.#dependencies.loadDraft && unconfirmedUpload(attachment)));
    }

    sync(): void {
        if (!this.#hasWork()) {
            this.stop();
            return;
        }
        if (this.#polling !== null) return;
        let failureStep = 0;
        const polling = startPollingLoop({
            label: POLLING_LABEL,
            intervalMs: () => (failureStep === 0 ? POLLING_INTERVAL_MS : Math.min(POLLING_MAX_INTERVAL_MS, POLLING_INTERVAL_MS * 2 ** failureStep * (0.8 + Math.random() * 0.4))),
            initialDelayMs: 1,
            run: async ({ signal }) => {
                const attachments = this.#dependencies.getAttachments();
                const pending = attachments.filter(pendingStatus);
                const uncertain = new Map<string, Map<string, ChatAttachment>>();
                for (const attachment of attachments) {
                    const { conversationId } = attachment;
                    if (!unconfirmedUpload(attachment) || conversationId === undefined) continue;
                    const group = uncertain.get(conversationId) ?? new Map<string, ChatAttachment>();
                    group.set(attachment.clientAttachmentId ?? attachment.id, attachment);
                    uncertain.set(conversationId, group);
                }
                let settled = true;
                for (const [conversationId, candidates] of uncertain) {
                    if (signal.aborted) break;
                    const outcome = await this.#readDraft(conversationId, candidates, signal);
                    settled = settled && outcome.type === 'settled';
                }
                for (let offset = 0; offset < pending.length && !signal.aborted; offset += MAX_PARALLEL_STATUS_READS) {
                    const results = await Promise.all(pending.slice(offset, offset + MAX_PARALLEL_STATUS_READS).map((attachment) => this.#read(attachment, signal)));
                    settled = settled && results.every((outcome) => outcome.type === 'settled');
                }
                failureStep = settled ? 0 : Math.min(failureStep + 1, 5);
                return this.#hasWork() ? 'continue' : 'stop';
            }
        });
        this.#polling = polling;
        polling.signal.addEventListener(
            'abort',
            () => {
                if (this.#polling !== polling) return;
                this.#polling = null;
            },
            { once: true }
        );
    }

    applyEvent(event: ConversationAttachmentChangedEvent): void {
        const attachment = this.#dependencies.getAttachments().find((candidate) => candidate.conversationId === event.convId && (candidate.clientAttachmentId ?? candidate.id) === event.attachment.clientAttachmentId);
        if (attachment !== undefined) this.apply(attachment, event.convId, event.attachment);
    }

    apply(attachment: ChatAttachment, conversationId: string, payload: PhysicalAttachmentPayload): void {
        const previous = attachment.parseStatus;
        if (!applyPhysicalAttachmentPayloadToChatAttachment(attachment, conversationId, payload)) return;
        this.#dependencies.syncUi();
        if (previous !== 'error' && attachment.parseStatus === 'error' && attachment.state === 'staged') {
            const reason = attachment.parseError?.trim() || i18n.t('documents.errors.parseFailed');
            const message = i18n.t('chat.attachments.parseErrorNotification', { name: attachment.name, error: reason });
            this.#dependencies.errorHandler(new Error(message), i18n.t('chat.upload.errorTitle'), message);
        }
    }

    async #readDraft(conversationId: string, candidates: ReadonlyMap<string, ChatAttachment>, signal: AbortSignal): Promise<AttachmentStatusReadOutcome> {
        const loadDraft = this.#dependencies.loadDraft;
        if (!loadDraft) return { type: 'settled' };
        try {
            const response = await loadDraft(conversationId, signal);
            if (signal.aborted) return { type: 'settled' };
            if (response.draft !== null && response.draft.convId !== conversationId) throw new Error('Attachment reconciliation draft has an unexpected conversation ID.');
            const payloads = (response.draft?.attachments ?? []).map(decodePhysicalAttachmentRecord);
            for (const payload of payloads) {
                const attachment = candidates.get(payload.clientAttachmentId);
                if (payload.state === 'staged' && attachment !== undefined && this.#dependencies.getAttachments().includes(attachment) && unconfirmedUpload(attachment)) {
                    this.apply(attachment, conversationId, payload);
                }
            }
            return { type: [...candidates.values()].some(unconfirmedUpload) ? 'unconfirmed' : 'settled' };
        } catch (error) {
            if (signal.aborted || isAbortError(error)) return { type: 'settled' };
            const unreported = [...candidates.values()].filter((attachment) => !this.#lastStatusRead.has(attachment));
            if (unreported.length > 0) {
                const observedAt = monotonicMs();
                for (const attachment of unreported) this.#lastStatusRead.set(attachment, observedAt);
                this.#dependencies.logger('warn', 'Could not reconcile attachment upload acceptance', ensureError(error));
            }
            return { type: 'retry', error: ensureError(error) };
        } finally {
            if (!signal.aborted) this.#recordUploadRecoveryRead(candidates);
        }
    }

    #recordUploadRecoveryRead(candidates: ReadonlyMap<string, ChatAttachment>): void {
        const owned = this.#dependencies.getAttachments();
        let changed = false;
        for (const attachment of candidates.values()) {
            if (!unconfirmedUpload(attachment) || !owned.includes(attachment)) continue;
            const reads = (this.#uploadRecoveryReads.get(attachment) ?? 0) + 1;
            this.#uploadRecoveryReads.set(attachment, reads);
            if (reads < MAX_UPLOAD_RECOVERY_READS) continue;
            attachment.uploadAcceptanceUnconfirmed = false;
            attachment.statusCheckUnavailable = false;
            attachment.state = 'unused';
            attachment.parseError = i18n.t('chat.attachments.unavailableReupload');
            changed = true;
        }
        if (changed) this.#dependencies.syncUi();
    }

    async #read(attachment: ChatAttachment, signal: AbortSignal): Promise<AttachmentStatusReadOutcome> {
        const { attachmentId, conversationId, attachmentRevision } = attachment;
        if (attachmentId === undefined || conversationId === undefined || this.#dependencies.loadStatus === null) return { type: 'settled' };
        const previous = this.#lastStatusRead.get(attachment) ?? monotonicMs();
        this.#lastStatusRead.set(attachment, previous);
        const stillCurrent = (): boolean => !signal.aborted && this.#dependencies.getAttachments().includes(attachment);
        try {
            const response = await this.#dependencies.loadStatus(conversationId, attachmentId, signal);
            if (stillCurrent()) {
                this.apply(attachment, conversationId, mapPhysicalAttachmentResponse(response));
                this.#lastStatusRead.set(attachment, monotonicMs());
            }
            return { type: 'settled' };
        } catch (error) {
            if (!stillCurrent() || isAbortError(error) || attachment.attachmentRevision !== attachmentRevision) return { type: 'settled' };
            if (error instanceof APIError && error.status === 404) {
                attachment.state = 'unused';
                attachment.parseStatus = 'error';
                attachment.parseError = i18n.t('chat.attachments.unavailableReupload');
                this.#dependencies.syncUi();
                return { type: 'settled' };
            }
            if (attachment.statusCheckUnavailable !== true && monotonicMs() - previous >= POLLING_WINDOW_MS) {
                attachment.statusCheckUnavailable = true;
                this.#dependencies.syncUi();
                this.#dependencies.logger('warn', 'Attachment status is temporarily unavailable', ensureError(error));
            }
            return { type: 'retry', error: ensureError(error) };
        }
    }
}

export { PhysicalAttachmentStatus };
export type { ChatAttachmentFailureReporter, LoadAttachmentDraft, LoadPhysicalAttachmentStatus };
