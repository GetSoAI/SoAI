/* SoAI - Chat feature attachment manager [frontend/assets/ts/features/chat/ChatAttachmentManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isAbortError } from '@core/errors/abort.ts';
import { ensureError, isErrorHttpStatus } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { drainCleanupStack } from '@core/lifecycle/cleanup.ts';
import { resolveHandledOperationCause } from '@core/operationErrorNotifier.ts';
import { ChangeNotificationSource } from '@core/primitives/changeNotificationSource.ts';
import { isArray } from '@core/typeGuards.ts';
import type { ChatAttachment, ChatAttachmentDraftSource } from '@features/chat/ChatTypes.ts';
import { buildChatAttachmentContentFragmentsFromAttachments, type ContentFragment } from '@features/chat/attachments/attachmentContentFragments.ts';
import type { ChatAttachmentIntake, ChatAttachmentManagerOptions, ChatAttachmentProcessorContract } from '@features/chat/attachments/attachmentManagerContracts.ts';
import { PhysicalAttachmentStatus } from '@features/chat/attachments/attachmentPhysicalLifecycle.ts';
import { physicalAttachmentUpdateDisposition } from '@features/chat/attachments/physicalAttachmentPayload.ts';
import { prepareChatAttachmentUploads, type AttachmentUploadSource } from '@features/chat/attachments/attachmentUploadPipeline.ts';
import { addResolvedSoaiPathAttachments, discardSoaiPathDraftAttachments, loadSoaiPathAttachmentPreviews } from '@features/chat/attachments/soaiPathDraftAttachmentCollection.ts';
import { isSoaiPathDraftRecord, type SoaiPathDraftRecord } from '@features/chat/attachments/soaiPathDraftRecords.ts';
import { SoaiPathImagePreviewLifecycle } from '@features/chat/attachments/soaiPathImagePreviewLifecycle.ts';

const attachmentDraftIdentity = (attachment: ChatAttachment): string => JSON.stringify([attachment.conversationId ?? null, attachment.id]);

class ChatAttachmentManager {
    readonly #captureIntake: () => ChatAttachmentIntake;
    readonly #transfers: ChatAttachmentManagerOptions['transfers'];
    #disposed = false;
    #pendingIntakes = 0;
    #uiManager: ChatAttachmentManagerOptions['uiManager'];
    #logger: ChatAttachmentManagerOptions['logger'];
    #errorHandler: ChatAttachmentManagerOptions['errorHandler'];
    #withdrawPhysicalUpload: ChatAttachmentManagerOptions['withdrawPhysicalUpload'];
    readonly #subscriptions: (() => void)[] = [];
    #physicalStatus: PhysicalAttachmentStatus;
    #removing = new Set<string>();
    #attachmentProcessor: ChatAttachmentProcessorContract;
    #withdrawnUploads = new Set<string>();
    #soaiPathImagePreviewLifecycle: SoaiPathImagePreviewLifecycle;
    #files: ChatAttachment[];
    #draftRevision: number;
    #draftCommitEpoch: number;
    #draftChangeNotifier: ChangeNotificationSource;
    #syncUiAfterAttachmentsChanged(): void {
        if (this.#disposed) return;
        this.#physicalStatus.sync();
        this.#uiManager.updateAttachmentsPreview();
        this.#uiManager.updateInputState();
        this.#draftChangeNotifier.notify();
    }

    constructor({ transfers, captureIntake, attachmentProcessor, uiManager, logger, errorHandler, withdrawPhysicalUpload, subscribeAttachmentChanged, loadSoaiPathImagePreview, loadAttachmentDraft, loadPhysicalAttachmentStatus, subscribeConnected }: ChatAttachmentManagerOptions) {
        if (!attachmentProcessor) {
            throw new Error('ChatAttachmentManager requires an attachment processor');
        }
        if (!uiManager) {
            throw new Error('ChatAttachmentManager requires a UI manager');
        }
        if (!logger) {
            throw new Error('ChatAttachmentManager requires a logger');
        }
        if (!errorHandler) {
            throw new Error('ChatAttachmentManager requires an error handler');
        }
        this.#transfers = transfers;
        this.#captureIntake = captureIntake;
        this.#uiManager = uiManager;
        this.#logger = logger;
        this.#errorHandler = errorHandler;
        this.#withdrawPhysicalUpload = withdrawPhysicalUpload;
        this.#attachmentProcessor = attachmentProcessor;
        this.#soaiPathImagePreviewLifecycle = new SoaiPathImagePreviewLifecycle({
            logger,
            loadPreview: loadSoaiPathImagePreview === undefined ? null : loadSoaiPathImagePreview
        });
        this.#files = [];
        this.#draftRevision = 0;
        this.#draftCommitEpoch = 0;
        this.#draftChangeNotifier = new ChangeNotificationSource();
        this.#physicalStatus = new PhysicalAttachmentStatus({
            getAttachments: () => this.#files.filter((attachment) => !this.#removing.has(attachmentDraftIdentity(attachment))),
            loadDraft: loadAttachmentDraft ?? null,
            loadStatus: loadPhysicalAttachmentStatus ?? null,
            logger,
            errorHandler,
            syncUi: () => {
                this.#draftRevision += 1;
                this.#syncUiAfterAttachmentsChanged();
            }
        });
        if (subscribeAttachmentChanged)
            this.#subscriptions.push(
                subscribeAttachmentChanged((event) => {
                    if (this.#disposed) return;
                    const attachment = this.#transfers?.attachmentFromEvent(event, this.#files);
                    if (attachment) this.restoreAttachments([attachment]);
                    this.#physicalStatus.applyEvent(event);
                })
            );
        if (subscribeConnected) this.#subscriptions.push(subscribeConnected(() => this.#physicalStatus.refresh()));
    }

    getAttachments(): ChatAttachment[] {
        return (this.#transfers?.project(this.#files) ?? [...this.#files]).filter((attachment) => !this.#withdrawnUploads.has(attachmentDraftIdentity(attachment)));
    }

    getDraftRevision(): number {
        return this.#draftRevision;
    }

    markDraftCommitStarted(): void {
        this.#draftCommitEpoch += 1;
    }

    subscribeDraftChanges(listener: () => void): () => void {
        return this.#draftChangeNotifier.subscribe(listener);
    }

    markKnowledgeAttachmentChanged(): void {
        this.#draftRevision += 1;
        this.#draftChangeNotifier.notify();
    }

    hasPendingAttachmentProcessing(): boolean {
        return this.#pendingIntakes > 0 || this.#files.some((file) => this.#removing.has(attachmentDraftIdentity(file))) || this.getAttachments().some((file) => file.parseStatus === 'processing');
    }

    hasPageOwnedAttachmentWork(): boolean {
        return this.#pendingIntakes > 0 || this.#removing.size > 0;
    }

    async waitForAttachments(attachments?: readonly ChatAttachment[]): Promise<void> {
        const list = attachments ?? this.#files;
        if (list.length === 0) {
            return;
        }
        await this.#attachmentProcessor.waitForAttachments(list);
    }

    buildContentFragmentsFromAttachments(attachments: ChatAttachment[]): ContentFragment[] {
        return buildChatAttachmentContentFragmentsFromAttachments(attachments);
    }

    addResolvedSoaiPathRecords(records: readonly SoaiPathDraftRecord[], draftSource: Extract<ChatAttachmentDraftSource, 'browse' | 'soaiLink'> = 'soaiLink'): number {
        const addedCount = addResolvedSoaiPathAttachments(
            {
                attachments: this.#files,
                imagePreviewLifecycle: this.#soaiPathImagePreviewLifecycle,
                isAttachmentPresent: (attachmentId) => this.#files.some((file) => file.id === attachmentId),
                syncUi: () => this.#syncUiAfterAttachmentsChanged()
            },
            records,
            draftSource
        );
        if (addedCount > 0) {
            this.#draftRevision += 1;
            this.#syncUiAfterAttachmentsChanged();
        }
        return addedCount;
    }

    discardSoaiPathDraftAttachments(materializeRecord: (record: SoaiPathDraftRecord) => void): number {
        const result = discardSoaiPathDraftAttachments(this.#files, this.#soaiPathImagePreviewLifecycle, (attachmentId) => this.#attachmentProcessor.abortAttachment(attachmentId));
        if (result.removed.length === 0) {
            return 0;
        }
        for (const attachment of result.removed) {
            if (isSoaiPathDraftRecord(attachment.soaiPathRecord)) materializeRecord(attachment.soaiPathRecord);
        }
        this.#files = result.attachments;
        this.#draftRevision += 1;
        this.#syncUiAfterAttachmentsChanged();
        return result.removed.length;
    }

    checkoutAttachments(attachments?: readonly ChatAttachment[]): ChatAttachment[] {
        const attachmentIds = attachments === undefined ? null : new Set(attachments.map((attachment) => attachment.id));
        const checkedOut = attachmentIds === null ? this.#files : this.#files.filter((attachment) => attachmentIds.has(attachment.id));
        this.#files = attachmentIds === null ? [] : this.#files.filter((attachment) => !attachmentIds.has(attachment.id));
        this.#soaiPathImagePreviewLifecycle.releaseAll(checkedOut);
        if (attachmentIds === null) {
            this.markDraftCommitStarted();
            this.#withdrawnUploads.clear();
            this.#physicalStatus.stop();
            this.#uiManager.clearAttachedFiles();
        } else {
            this.#physicalStatus.sync();
            this.#uiManager.updateAttachmentsPreview();
        }
        this.#uiManager.updateInputState();
        if (checkedOut.length > 0) {
            this.#draftRevision += 1;
            this.#draftChangeNotifier.notify();
        }
        return checkedOut;
    }

    readonly restoreAttachments = (attachments: ChatAttachment[]): void => {
        const restored = isArray(attachments) ? [...attachments] : [];
        const merged: ChatAttachment[] = [...this.#files];
        const addedAttachments: ChatAttachment[] = [];
        let updated = false;
        for (const attachment of restored) {
            if (!attachment || this.#withdrawnUploads.has(attachmentDraftIdentity(attachment))) continue;
            const existing = merged.find((candidate) => candidate.id === attachment.id);
            if (existing !== undefined) {
                if (this.#removing.has(attachmentDraftIdentity(existing))) continue;
                if (attachment.state === 'staged' && physicalAttachmentUpdateDisposition(existing, attachment.conversationId, attachment) === 'advance') {
                    Object.assign(existing, attachment, { file: existing.file, statusCheckUnavailable: false });
                    updated = true;
                }
                continue;
            }
            merged.push(attachment);
            addedAttachments.push(attachment);
        }
        const changed = updated || addedAttachments.length > 0;
        this.#files = merged;
        if (changed) {
            this.#draftRevision += 1;
            loadSoaiPathAttachmentPreviews({
                attachments: addedAttachments,
                imagePreviewLifecycle: this.#soaiPathImagePreviewLifecycle,
                isAttachmentPresent: (attachmentId) => this.#files.some((file) => file.id === attachmentId),
                syncUi: () => this.#syncUiAfterAttachmentsChanged()
            });
        }
        this.#physicalStatus.sync();
        this.#uiManager.updateAttachmentsPreview();
        this.#uiManager.updateInputState();
        if (changed) {
            this.#draftChangeNotifier.notify();
        }
    };

    captureIntake(): ChatAttachmentIntake {
        const intake = this.#captureIntake();
        const epoch = this.#draftCommitEpoch;
        return { ...intake, scope: { signal: intake.scope.signal, isCurrent: () => !this.#disposed && this.#draftCommitEpoch === epoch && intake.scope.isCurrent() } };
    }

    async #processUpload(attachment: ChatAttachment, conversationId: string): Promise<void> {
        try {
            await this.#attachmentProcessor.processAttachment(attachment, conversationId);
        } catch (error) {
            if (isErrorHttpStatus(error, 499)) {
                if (!this.#disposed && this.#files.includes(attachment)) this.checkoutAttachments([attachment]);
                return;
            }
            if (this.#removing.has(attachmentDraftIdentity(attachment)) || isAbortError(error) || attachment.attachmentId !== undefined) return;
            const processingError = ensureError(error);
            if (!this.#disposed && this.#files.includes(attachment) && this.#physicalStatus.trackUnconfirmedUpload(attachment, processingError)) return;
            attachment.parseStatus = 'error';
            attachment.parseError = resolveHandledOperationCause(processingError) ?? processingError.message;
            this.#logger('error', 'Attachment upload failed', processingError);
            const message = i18n.t('chat.attachments.parseErrorNotification', { name: attachment.name, error: attachment.parseError });
            this.#errorHandler(processingError, i18n.t('chat.upload.errorTitle'), message);
        } finally {
            if (this.#files.includes(attachment)) this.#syncUiAfterAttachmentsChanged();
        }
    }

    async #stageUploads(attachments: ChatAttachment[], intake: ChatAttachmentIntake): Promise<Promise<void>[]> {
        if (attachments.length === 0 || !intake.scope.isCurrent()) return [];
        let conversationId: string | null;
        try {
            conversationId = await intake.acceptConversation();
            if (conversationId === null || !intake.scope.isCurrent()) return [];
        } catch (error) {
            if (!intake.scope.isCurrent() || isAbortError(error)) return [];
            throw ensureError(error);
        }
        const uploads = [];
        for (const attachment of attachments) {
            attachment.conversationId = conversationId;
            this.#files.push(attachment);
            uploads.push(this.#processUpload(attachment, conversationId));
        }
        this.#draftRevision += 1;
        return uploads;
    }

    async handleUpload(files: File[], inputArguments: { source: AttachmentUploadSource; visionSupported: boolean; intake?: ChatAttachmentIntake }): Promise<void> {
        const intake = inputArguments.intake ?? this.captureIntake();
        if (!intake.scope.isCurrent()) return;
        if (intake.transferPrivateFiles) return intake.transferPrivateFiles(files);
        this.#pendingIntakes += 1;
        let uploads: Promise<void>[];
        try {
            this.#syncUiAfterAttachmentsChanged();
            const attachments = await prepareChatAttachmentUploads({
                scope: intake.scope,
                files,
                source: inputArguments.source,
                visionSupported: inputArguments.visionSupported,
                logger: this.#logger,
                errorHandler: this.#errorHandler
            });
            uploads = await this.#stageUploads(attachments, intake);
        } finally {
            this.#pendingIntakes -= 1;
            this.#syncUiAfterAttachmentsChanged();
        }
        await Promise.all(uploads);
    }

    async removeAttachedFile(fileId: string, materializeRecord: (record: SoaiPathDraftRecord) => void): Promise<void> {
        const attachment = this.getAttachments().find((file) => file.id === fileId);
        if (attachment === undefined || this.#removing.has(attachmentDraftIdentity(attachment))) return;
        const isProjectedTransfer = !this.#files.includes(attachment);
        if (isProjectedTransfer) this.#files.push(attachment);
        this.#removing.add(attachmentDraftIdentity(attachment));
        this.#syncUiAfterAttachmentsChanged();
        try {
            this.#attachmentProcessor.abortAttachment(attachment.id);
            if (isProjectedTransfer && this.#transfers) await this.#transfers.remove(fileId);
            else if (attachment.conversationId !== undefined && this.#withdrawPhysicalUpload) {
                await this.#withdrawPhysicalUpload(attachment.conversationId, attachment.clientAttachmentId ?? attachment.id);
            }
            if (!this.#disposed && attachment.conversationId !== undefined) this.#withdrawnUploads.add(attachmentDraftIdentity(attachment));
            this.#files = this.#files.filter((file) => file.id !== attachment.id || file.conversationId !== attachment.conversationId);
            this.#draftRevision += 1;
            this.#soaiPathImagePreviewLifecycle.release(attachment);
            if (isSoaiPathDraftRecord(attachment.soaiPathRecord)) materializeRecord(attachment.soaiPathRecord);
        } catch (error) {
            if (!this.#disposed && this.#files.includes(attachment) && !isAbortError(error)) {
                const removalError = ensureError(error);
                const message = resolveHandledOperationCause(removalError) ?? i18n.t('common.notifications.actionFailed');
                if (attachment.attachmentId === undefined) {
                    attachment.parseStatus = 'error';
                    attachment.parseError = message;
                }
                this.#errorHandler(removalError, i18n.t('chat.upload.errorTitle'), message);
            }
        } finally {
            this.#removing.delete(attachmentDraftIdentity(attachment));
            this.#syncUiAfterAttachmentsChanged();
        }
    }

    dispose(): void {
        this.#disposed = true;
        this.#physicalStatus.stop();
        this.#soaiPathImagePreviewLifecycle.dispose();
        drainCleanupStack(this.#subscriptions, (error) => this.#logger('warn', 'Failed to unsubscribe chat attachment events', error));
    }
}

export { ChatAttachmentManager };
