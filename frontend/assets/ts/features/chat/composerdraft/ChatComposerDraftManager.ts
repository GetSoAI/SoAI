/* SoAI - Chat composer draft persistence manager [frontend/assets/ts/features/chat/composerdraft/ChatComposerDraftManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { createAbortSignalScope, isAbortError } from '@core/errors/abort.ts';
import type { ConversationDraftChangedEvent } from '@core/realtime/eventcontracts/chatControlContracts.ts';
import { normalizeConversationId } from '@features/chat/validation/ids.ts';
import { ComposerDraftClientMutations } from '@features/chat/composerdraft/composerDraftClientMutations.ts';
import { buildProjectionSignature, isProjectionEmpty, projectComposerDraft } from '@features/chat/composerdraft/composerDraftEntryProjection.ts';
import { ComposerDraftMemoryStore } from '@features/chat/composerdraft/composerDraftMemoryStore.ts';
import { ComposerDraftLoadRegistry } from '@features/chat/composerdraft/composerDraftLoadRegistry.ts';
import { emptyParsedComposerDraft } from '@features/chat/composerdraft/composerDraftParsing.ts';
import { ComposerDraftPersister } from '@features/chat/composerdraft/composerDraftPersister.ts';
import { ComposerDraftSaveChain } from '@features/chat/composerdraft/composerDraftSaveChain.ts';
import { presentComposerDraftRestoreFailure, trackComposerDraftTaskFailure } from '@features/chat/composerdraft/composerDraftTaskLogging.ts';
import { ComposerDraftOwnershipState, type ComposerDraftOwnershipSnapshot, type ComposerDraftTransferMode } from '@features/chat/composerdraft/ComposerDraftOwnershipState.ts';
import { ComposerDraftRevisionState } from '@features/chat/composerdraft/ComposerDraftRevisionState.ts';
import { ComposerDraftDebounce } from '@features/chat/composerdraft/ComposerDraftDebounce.ts';
import type { ComposerDraftFlushOptions, ComposerDraftLoadSettlement, ComposerDraftManagerDependencies, ComposerDraftSubmission, ComposerDraftSurfaceSnapshot, ComposerDraftTransferTicket, ComposerDraftWrite, ParsedComposerDraft } from '@features/chat/composerdraft/composerDraftTypes.ts';

class ChatComposerDraftManager {
    readonly #dependencies: ComposerDraftManagerDependencies;
    readonly #saveChain = new ComposerDraftSaveChain();
    readonly #memoryDrafts = new ComposerDraftMemoryStore();
    readonly #draftLoads: ComposerDraftLoadRegistry;
    readonly #mutations = new ComposerDraftClientMutations();
    readonly #revisions: ComposerDraftRevisionState;
    readonly #debounce: ComposerDraftDebounce;
    readonly #persister: ComposerDraftPersister;
    readonly #ownership: ComposerDraftOwnershipState;
    #disposed = false;
    #applying = false;
    #surfaceRevision = 0;
    #appliedSignature = buildProjectionSignature('', '', []);
    #unsubscribeAttachments: (() => void) | null = null;
    #unsubscribeDraftEvents: (() => void) | null = null;
    constructor(dependencies: ComposerDraftManagerDependencies) {
        this.#dependencies = dependencies;
        this.#ownership = new ComposerDraftOwnershipState(normalizeConversationId(dependencies.getCurrentConversationId()) || null);
        this.#draftLoads = new ComposerDraftLoadRegistry({ api: dependencies.api, memoryDrafts: this.#memoryDrafts, saveChain: this.#saveChain, isConversationPersisted: dependencies.isConversationPersisted });
        this.#revisions = new ComposerDraftRevisionState(dependencies.showNotification);
        this.#debounce = new ComposerDraftDebounce(dependencies);
        this.#persister = new ComposerDraftPersister({
            managerDependencies: dependencies,
            memoryDrafts: this.#memoryDrafts,
            saveChain: this.#saveChain,
            mutations: this.#mutations,
            getOwnerConversationId: () => this.#ownership.conversationId,
            markApplied: (projection, revision) => {
                if (this.#projectCurrent().signature === projection.signature) this.#appliedSignature = projection.signature;
                if (projection.conversationId !== null) this.#revisions.saveSubmissionRevision(projection.conversationId, projection.mutationToken, revision, false);
            },
            getRevision: (conversationId) => this.#revisions.get(conversationId),
            recordRevision: (conversationId, revision, conflicted) => this.#revisions.record(conversationId, revision, conflicted),
            observeRevision: (conversationId, revision) => this.#revisions.observe(conversationId, revision),
            reloadRemoteDraft: (conversationId) => terminateHandledPromise(this.#reloadDraftFromEvent(conversationId))
        });
    }

    ensureInitialized(): void {
        if (this.#disposed || this.#unsubscribeAttachments !== null) {
            return;
        }
        this.#unsubscribeAttachments = this.#dependencies.attachmentManager.subscribeDraftChanges(() => this.notifyComposerChanged());
        this.#unsubscribeDraftEvents = this.#dependencies.subscribeDraftChanged((event) => this.#handleDraftChangedEvent(event));
    }

    notifyComposerChanged(): void {
        if (this.#disposed || this.#applying) {
            return;
        }
        this.#ownership.noteMutation();
        if (this.#ownership.phase === 'loading') return;
        const projection = this.#projectCurrent();
        if (projection.signature === this.#appliedSignature) {
            return;
        }
        this.#debounce.clear();
        if (isProjectionEmpty(projection)) {
            trackComposerDraftTaskFailure(this.flushNow('empty'), this.#dependencies, 'Failed to delete empty composer draft');
            return;
        }
        this.#debounce.schedule(() => {
            trackComposerDraftTaskFailure(this.flushNow('debounce'), this.#dependencies, 'Failed to save composer draft');
        });
    }

    captureSurfaceSnapshot(): ComposerDraftSurfaceSnapshot {
        this.ensureInitialized();
        const ownership = this.#ownership.snapshot();
        return { conversationId: ownership.conversationId, generation: ownership.generation, mutationToken: ownership.mutationToken, surfaceRevision: this.#surfaceRevision, mode: ownership.mode, signature: this.#projectCurrent().signature };
    }

    matchesSurfaceSnapshot(snapshot: ComposerDraftSurfaceSnapshot, adoptedConversationId?: string, options: { content?: 'unchanged' | 'allow-changes' } = {}): boolean {
        return !this.#disposed && this.#ownership.matchesCurrentOrAdopted(snapshot, adoptedConversationId) && (options.content === 'allow-changes' || (!this.#ownership.surfaceChangedSince(snapshot) && this.#surfaceRevision === snapshot.surfaceRevision && this.#projectCurrent().signature === snapshot.signature));
    }

    async flushNow(reason: string, options: ComposerDraftFlushOptions = {}): Promise<void> {
        await this.#flushProjection(reason, options);
    }

    async settleEmptyDraft(): Promise<boolean> {
        return await this.#flushProjection('accepted input', {}, true);
    }

    async prepareSubmission(): Promise<ComposerDraftSubmission> {
        const projection = this.#projectCurrent();
        const { conversationId, mutationToken } = projection;
        if (conversationId && this.#dependencies.isConversationPersisted(conversationId) && !isProjectionEmpty(projection)) {
            const saved = projection.signature === this.#appliedSignature ? this.#revisions.submissionRevision(conversationId, mutationToken) : null;
            if (saved !== null) return { revision: saved.revision, recoverLegacy: saved.restored };
            this.#debounce.clear();
            await this.#persister.persist(projection, {});
            const persisted = this.#revisions.submissionRevision(conversationId, mutationToken);
            if (persisted !== null) return { revision: persisted.revision };
        }
        return { localId: `${this.#mutations.clientId}:${mutationToken}` };
    }

    async #flushProjection(reason: string, options: ComposerDraftFlushOptions, onlyEmpty = false): Promise<boolean> {
        if (this.#disposed && reason !== 'dispose') {
            return false;
        }
        const projection = this.#projectCurrent();
        const isEmpty = isProjectionEmpty(projection);
        if (onlyEmpty && !isEmpty) return false;
        this.#debounce.clear();
        const preservingRemoteDraft = this.#ownership.phase === 'loading' && !this.#ownership.isLocalProjectionAuthoritative();
        if (!projection.conversationId || (preservingRemoteDraft && projection.signature === this.#appliedSignature)) return false;
        return await this.#persister.persist(projection, options, projection.signature === this.#appliedSignature);
    }

    beginComposerTransfer(nextConversationId: string | null, options: { mode: ComposerDraftTransferMode; signal?: AbortSignal; knownEmpty?: boolean }): ComposerDraftTransferTicket {
        this.ensureInitialized();
        const normalizedNextId = normalizeConversationId(nextConversationId) || null;
        if (this.#ownership.conversationId) {
            this.#debounce.clear();
            trackComposerDraftTaskFailure(this.#ownership.isLocalProjectionAuthoritative() ? this.#persister.persist(this.#projectCurrent(), {}) : this.flushNow('transfer'), this.#dependencies, 'Failed to save composer draft during transfer');
        }
        const ownership = this.#ownership.begin(normalizedNextId, options.mode);
        if (options.mode === 'restore') this.#applyDraft(emptyParsedComposerDraft(), ownership);
        const transferAbortController = new AbortController();
        const transferSignalScope = createAbortSignalScope([options.signal, transferAbortController.signal]);
        if (options.knownEmpty === true) this.#draftLoads.clear();
        const draftLoad = options.knownEmpty === true ? Promise.resolve(emptyParsedComposerDraft()) : this.#draftLoads.readLatest(normalizedNextId, transferSignalScope.signal);
        const draftPromise = draftLoad
            .then(
                (draft): ComposerDraftLoadSettlement => ({ status: 'ready', draft }),
                (error): ComposerDraftLoadSettlement => ({ status: 'failed', error: ensureError(error) })
            )
            .finally(transferSignalScope.cleanup);
        let completionPromise: Promise<void> | null = null;
        return {
            complete: async () => {
                if (transferAbortController.signal.aborted) return;
                completionPromise ??= this.#completeTransfer(ownership, draftPromise, transferSignalScope.signal);
                await completionPromise;
            },
            cancel: () => {
                if (transferAbortController.signal.aborted) return;
                transferAbortController.abort();
                this.#ownership.finish(ownership, true);
            }
        };
    }

    discardConversation(conversationId: string): void {
        const normalizedConversationId = normalizeConversationId(conversationId);
        if (!normalizedConversationId) return;
        this.#memoryDrafts.delete(normalizedConversationId);
        this.#revisions.discard(normalizedConversationId);
        if (this.#ownership.discard(normalizedConversationId)) this.#appliedSignature = buildProjectionSignature('', '', []);
    }

    dispose(): void {
        if (this.#disposed) return;
        trackComposerDraftTaskFailure(this.flushNow('dispose'), this.#dependencies, 'Failed to flush composer draft during disposal');
        this.#disposed = true;
        this.#debounce.clear();
        this.#draftLoads.clear();
        this.#unsubscribeAttachments?.();
        this.#unsubscribeDraftEvents?.();
        this.#unsubscribeAttachments = null;
        this.#unsubscribeDraftEvents = null;
    }

    #projectCurrent(): ComposerDraftWrite {
        const conversationId = normalizeConversationId(this.#ownership.conversationId ?? this.#dependencies.getCurrentConversationId()) || null;
        const projection = projectComposerDraft({
            conversationId,
            text: this.#dependencies.readText(),
            sourceText: this.#dependencies.readSourceText(),
            attachments: this.#dependencies.attachmentManager.getAttachments()
        });
        return { ...projection, mutationToken: this.#ownership.snapshot().mutationToken };
    }

    async #completeTransfer(ownership: ComposerDraftOwnershipSnapshot, draftPromise: Promise<ComposerDraftLoadSettlement>, signal?: AbortSignal): Promise<void> {
        let restoreFailurePresented = false;
        try {
            const settlement = await draftPromise;
            if (this.#disposed || !this.#ownership.isCurrent(ownership, signal)) return;
            let loadResult: { draft: ParsedComposerDraft; degraded: boolean };
            if (settlement.status === 'failed') {
                if (isAbortError(settlement.error)) return;
                presentComposerDraftRestoreFailure(this.#dependencies, 'Failed to restore composer draft', settlement.error);
                restoreFailurePresented = true;
                loadResult = { draft: emptyParsedComposerDraft(), degraded: true };
            } else {
                loadResult = { draft: settlement.draft, degraded: false };
            }
            const conversationId = ownership.conversationId;
            const deferredRevision = this.#ownership.highestDeferredRevision(ownership);
            if (conversationId !== null && deferredRevision > loadResult.draft.revision) {
                const reread = await this.#draftLoads.read(conversationId, signal);
                if (this.#disposed || !this.#ownership.isCurrent(ownership, signal)) return;
                const latestDeferredRevision = this.#ownership.highestDeferredRevision(ownership);
                if (reread.revision < latestDeferredRevision) {
                    this.#revisions.record(conversationId, latestDeferredRevision, true);
                    const localProjectionAuthoritative = this.#ownership.isLocalProjectionAuthoritative();
                    if (localProjectionAuthoritative) this.#appliedSignature = reread.signature;
                    this.#ownership.finish(ownership, true);
                    if (localProjectionAuthoritative) this.#scheduleCurrentPersistence();
                    else terminateHandledPromise(this.#reloadDraftFromEvent(conversationId));
                    return;
                }
                loadResult = { draft: reread, degraded: false };
            }
            if (conversationId !== null) this.#revisions.record(conversationId, loadResult.draft.revision, false);
            const surfaceChanged = this.#ownership.surfaceChangedSince(ownership) || this.#projectCurrent().signature !== this.#appliedSignature;
            if (ownership.mode === 'adopt-current' || surfaceChanged) {
                if (conversationId !== null && surfaceChanged) this.#revisions.record(conversationId, loadResult.draft.revision, true);
                this.#appliedSignature = loadResult.draft.signature;
                this.#ownership.finish(ownership, loadResult.degraded);
                this.#scheduleCurrentPersistence();
                return;
            }
            try {
                this.#applyDraft(loadResult.draft, ownership);
                this.#ownership.finish(ownership, loadResult.degraded);
            } catch (error) {
                presentComposerDraftRestoreFailure(this.#dependencies, 'Failed to apply composer draft', ensureError(error));
                this.#ownership.finish(ownership, true);
            }
        } catch (error) {
            if (isAbortError(error) || !this.#ownership.isCurrent(ownership, signal)) return;
            if (!restoreFailurePresented) presentComposerDraftRestoreFailure(this.#dependencies, 'Failed to reconcile composer draft during transfer', ensureError(error));
            const localProjectionAuthoritative = this.#ownership.isLocalProjectionAuthoritative();
            this.#ownership.finish(ownership, true);
            if (localProjectionAuthoritative) this.#scheduleCurrentPersistence();
        }
    }

    #scheduleCurrentPersistence(): void {
        const projection = this.#projectCurrent();
        if (projection.conversationId === null || projection.signature === this.#appliedSignature) return;
        trackComposerDraftTaskFailure(this.#persister.persist(projection, {}), this.#dependencies, 'Failed to save composer draft after ownership transfer');
    }

    async #reloadDraftFromEvent(conversationId: string, fromUpload = false): Promise<void> {
        if (this.#ownership.conversationId !== conversationId || this.#ownership.phase === 'loading') return;
        const ownership = this.#ownership.snapshot();
        const attachmentsAtRead = new Set(this.#dependencies.attachmentManager.getAttachments().map((attachment) => attachment.id));
        try {
            const draft = await this.#draftLoads.readLatest(conversationId);
            if (this.#disposed || !this.#ownership.isCurrent(ownership)) return;
            if (draft.revision < this.#revisions.get(conversationId)) return;
            if (this.#projectCurrent().signature !== this.#appliedSignature) {
                this.#revisions.record(conversationId, draft.revision, !fromUpload);
                if (!fromUpload) return;
                const currentIds = new Set(this.#dependencies.attachmentManager.getAttachments().map((attachment) => attachment.id));
                this.#applying = true;
                try {
                    this.#dependencies.attachmentManager.restoreAttachments(draft.attachments.filter((attachment) => currentIds.has(attachment.id) || !attachmentsAtRead.has(attachment.id)));
                } finally {
                    this.#applying = false;
                }
                if (this.#projectCurrent().signature === draft.signature) this.#appliedSignature = draft.signature;
                return;
            }
            this.#applyDraft(draft, ownership, true);
        } catch (error) {
            if (!isAbortError(error) && !this.#disposed && this.#ownership.isCurrent(ownership)) presentComposerDraftRestoreFailure(this.#dependencies, 'Failed to apply composer draft event', ensureError(error));
        }
    }

    #applyDraft(draft: ParsedComposerDraft, ownership: ComposerDraftOwnershipSnapshot, retainLocalUploads = false): void {
        try {
            if (!this.#ownership.isCurrent(ownership)) return;
            this.#dependencies.validateSourceProjection(draft.text, draft.sourceText, draft.soaiPathRecords);
            if (!this.#ownership.isCurrent(ownership)) return;
            this.#applying = true;
            this.#dependencies.restoreSourceProjection(draft.text, draft.sourceText, draft.soaiPathRecords);
            this.#dependencies.setText(draft.text);
            const restoredIds = new Set(draft.attachments.map((attachment) => attachment.id));
            this.#dependencies.attachmentManager.checkoutAttachments(retainLocalUploads ? this.#dependencies.attachmentManager.getAttachments().filter((attachment) => !restoredIds.has(attachment.id) && (attachment.file === null || attachment.attachmentId !== undefined)) : undefined);
            this.#dependencies.attachmentManager.restoreAttachments(draft.attachments);
            this.#dependencies.attachmentManager.addResolvedSoaiPathRecords(draft.soaiPathRecords);
            this.#dependencies.refreshComposerUi();
            this.#dependencies.noteInputDraftChanged(draft.text);
            this.#surfaceRevision += 1;
            this.#appliedSignature = draft.signature;
            if (ownership.conversationId !== null) {
                this.#revisions.record(ownership.conversationId, draft.revision, false);
                this.#revisions.saveSubmissionRevision(ownership.conversationId, ownership.mutationToken, draft.revision, true);
            }
        } finally {
            this.#applying = false;
        }
    }

    #handleDraftChangedEvent(changedEvent: ConversationDraftChangedEvent): void {
        if (changedEvent.convId !== this.#ownership.conversationId) {
            return;
        }
        const currentRevision = this.#revisions.get(changedEvent.convId);
        if (changedEvent.revision <= currentRevision) return;
        if (this.#ownership.phase === 'loading') {
            if (changedEvent.clientId === this.#mutations.clientId) this.#revisions.record(changedEvent.convId, changedEvent.revision, false);
            this.#ownership.deferRevision(changedEvent.revision);
            return;
        }
        if (changedEvent.clientId === this.#mutations.clientId) {
            this.#revisions.record(changedEvent.convId, changedEvent.revision, false);
            return;
        }
        if (changedEvent.clientId === 'server:attachment-upload') {
            terminateHandledPromise(this.#reloadDraftFromEvent(changedEvent.convId, true));
            return;
        }
        if (this.#projectCurrent().signature !== this.#appliedSignature) {
            this.#revisions.record(changedEvent.convId, changedEvent.revision, true);
            return;
        }
        if (changedEvent.deleted) {
            try {
                this.#applyDraft(emptyParsedComposerDraft(changedEvent.revision), this.#ownership.snapshot(), true);
            } catch (error) {
                presentComposerDraftRestoreFailure(this.#dependencies, 'Failed to apply deleted composer draft event', ensureError(error));
            }
            return;
        }
        terminateHandledPromise(this.#reloadDraftFromEvent(changedEvent.convId));
    }
}

export { ChatComposerDraftManager };
