/* SoAI - Chat composer draft write pipeline (memory + API persistence) [frontend/assets/ts/features/chat/composerdraft/composerDraftPersister.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { extractErrorCode } from '@core/errors/coerce.ts';
import { APIError } from '@core/apiError.ts';
import type { ConversationDraftResponse } from '@core/api/contracts/chatQueueDraftContracts.ts';
import { type ComposerDraftClientMutations, buildComposerDraftMutationPayloadFields, buildComposerDraftMutationRequestOptions } from '@features/chat/composerdraft/composerDraftClientMutations.ts';
import { isProjectionEmpty } from '@features/chat/composerdraft/composerDraftEntryProjection.ts';
import { resolveComposerDraftKeepaliveOptions } from '@features/chat/composerdraft/composerDraftKeepalive.ts';
import type { ComposerDraftMemoryStore } from '@features/chat/composerdraft/composerDraftMemoryStore.ts';
import type { ComposerDraftSaveChain } from '@features/chat/composerdraft/composerDraftSaveChain.ts';
import type { ComposerDraftFlushOptions, ComposerDraftManagerDependencies, ComposerDraftWrite } from '@features/chat/composerdraft/composerDraftTypes.ts';

type ComposerDraftConflictResolution = 'retry-local' | 'keep-remote';

interface ComposerDraftPersisterDependencies {
    readonly managerDependencies: ComposerDraftManagerDependencies;
    readonly memoryDrafts: ComposerDraftMemoryStore;
    readonly saveChain: ComposerDraftSaveChain;
    readonly mutations: ComposerDraftClientMutations;
    readonly getOwnerConversationId: () => string | null;
    readonly markApplied: (projection: ComposerDraftWrite, revision: number) => void;
    readonly getRevision: (conversationId: string) => number;
    readonly recordRevision: (conversationId: string, revision: number, conflicted: boolean) => void;
    readonly observeRevision: (conversationId: string, revision: number) => void;
    readonly reloadRemoteDraft: (conversationId: string) => void;
}

class ComposerDraftPersister {
    readonly #dependencies: ComposerDraftManagerDependencies;
    readonly #memoryDrafts: ComposerDraftMemoryStore;
    readonly #saveChain: ComposerDraftSaveChain;
    readonly #mutations: ComposerDraftClientMutations;
    readonly #getOwnerConversationId: () => string | null;
    readonly #markApplied: ComposerDraftPersisterDependencies['markApplied'];
    readonly #getRevision: (conversationId: string) => number;
    readonly #recordRevision: (conversationId: string, revision: number, conflicted: boolean) => void;
    readonly #observeRevision: (conversationId: string, revision: number) => void;
    readonly #reloadRemoteDraft: (conversationId: string) => void;
    readonly #pending = new Map<string, { projection: ComposerDraftWrite; immediate: boolean; promise: Promise<boolean> }>();
    #tooLongNotificationShown = false;

    constructor(initialize: ComposerDraftPersisterDependencies) {
        this.#dependencies = initialize.managerDependencies;
        this.#memoryDrafts = initialize.memoryDrafts;
        this.#saveChain = initialize.saveChain;
        this.#mutations = initialize.mutations;
        this.#getOwnerConversationId = initialize.getOwnerConversationId;
        this.#markApplied = initialize.markApplied;
        this.#getRevision = initialize.getRevision;
        this.#recordRevision = initialize.recordRevision;
        this.#observeRevision = initialize.observeRevision;
        this.#reloadRemoteDraft = initialize.reloadRemoteDraft;
    }

    async persist(projection: ComposerDraftWrite, options: ComposerDraftFlushOptions, alreadyApplied = false): Promise<boolean> {
        const conversationId = projection.conversationId;
        if (!conversationId) return false;
        const pending = this.#pending.get(conversationId);
        const sameDraft = pending?.projection.signature === projection.signature && pending.projection.mutationToken === projection.mutationToken;
        const immediate = options.immediate === true;
        if (sameDraft && (!immediate || pending.immediate)) return await pending.promise;
        if (alreadyApplied && (!pending || sameDraft)) return isProjectionEmpty(projection);
        const promise = this.#write(conversationId, projection, options).finally(() => {
            if (this.#pending.get(conversationId)?.promise === promise) this.#pending.delete(conversationId);
        });
        this.#pending.set(conversationId, { projection, immediate, promise });
        return await promise;
    }

    async #write(conversationId: string, projection: ComposerDraftWrite, options: ComposerDraftFlushOptions): Promise<boolean> {
        if (!this.#dependencies.isConversationPersisted(conversationId)) {
            if (isProjectionEmpty(projection)) {
                this.#memoryDrafts.delete(conversationId);
                this.#markAppliedForOwner(conversationId, projection, 0);
                return true;
            }
            this.#memoryDrafts.saveProjection(conversationId, projection, this.#dependencies.attachmentManager.getAttachments());
            this.#markAppliedForOwner(conversationId, projection, 0);
            return false;
        }
        if (projection.textTooLong) {
            if (!this.#tooLongNotificationShown) {
                this.#dependencies.showNotification(i18n.t('chat.draft.tooLong'), 'warning');
                this.#tooLongNotificationShown = true;
            }
            return false;
        }
        this.#tooLongNotificationShown = false;
        if (isProjectionEmpty(projection)) {
            let settled = false;
            const deleteDraft = async (isCurrent: () => boolean): Promise<void> => {
                settled = await this.#persistWithRevisionRetry(conversationId, projection, 'keep-remote', isCurrent, async (baseRevision) => await this.#dependencies.api.delete(conversationId, buildComposerDraftMutationRequestOptions(this.#mutations.next(), baseRevision, resolveComposerDraftKeepaliveOptions(options.keepalive, undefined))));
            };
            await this.#dispatch(conversationId, options, deleteDraft);
            return settled;
        }
        const saveDraft = async (isCurrent: () => boolean): Promise<void> => {
            await this.#persistWithRevisionRetry(conversationId, projection, 'retry-local', isCurrent, async (baseRevision) => {
                const payload = {
                    text: projection.text,
                    sourceText: projection.sourceText,
                    attachmentContent: projection.attachmentContent,
                    ...buildComposerDraftMutationPayloadFields(this.#mutations.next(), baseRevision)
                };
                return await this.#dependencies.api.save(conversationId, payload, resolveComposerDraftKeepaliveOptions(options.keepalive, payload));
            });
        };
        await this.#dispatch(conversationId, options, saveDraft);
        return false;
    }

    async #dispatch(conversationId: string, options: ComposerDraftFlushOptions, operation: (isCurrent: () => boolean) => Promise<void>): Promise<void> {
        if (options.immediate === true) {
            await this.#saveChain.runImmediately(conversationId, operation);
            return;
        }
        await this.#saveChain.enqueue(conversationId, operation);
    }

    async #persistWithRevisionRetry(conversationId: string, projection: ComposerDraftWrite, conflictResolution: ComposerDraftConflictResolution, isCurrent: () => boolean, execute: (baseRevision: number) => Promise<ConversationDraftResponse>): Promise<boolean> {
        let response: ConversationDraftResponse;
        let retried = false;
        try {
            response = await execute(this.#getRevision(conversationId));
        } catch (error) {
            if (extractErrorCode(error) !== 'conversation_draft_revision_conflict' || !isCurrent()) {
                throw error;
            }
            const authoritative = await this.#dependencies.api.get(conversationId);
            if (!isCurrent()) {
                this.#observeRevision(conversationId, authoritative.revision);
                return false;
            }
            const changedElsewhere = authoritative.draft?.clientId !== this.#mutations.clientId;
            if (conflictResolution === 'keep-remote' && changedElsewhere) {
                this.#settleWithoutDelete(conversationId, projection, authoritative.revision);
                if (authoritative.draft !== null) this.#reloadRemoteDraft(conversationId);
                return authoritative.draft === null;
            }
            this.#recordRevision(conversationId, authoritative.revision, changedElsewhere);
            response = await execute(authoritative.revision);
            retried = true;
        }
        if (!isCurrent()) {
            this.#observeRevision(conversationId, response.revision);
            return false;
        }
        const knownRevision = this.#getRevision(conversationId);
        if (response.revision < knownRevision) {
            if (conflictResolution === 'keep-remote') {
                this.#settleWithoutDelete(conversationId, projection, knownRevision);
                this.#reloadRemoteDraft(conversationId);
                return false;
            }
            this.#recordRevision(conversationId, knownRevision, true);
            if (retried) throw this.#revisionConflict();
            response = await execute(knownRevision);
            if (!isCurrent()) {
                this.#observeRevision(conversationId, response.revision);
                return false;
            }
            if (response.revision < this.#getRevision(conversationId)) {
                throw this.#revisionConflict();
            }
        }
        this.#recordRevision(conversationId, response.revision, false);
        this.#markAppliedForOwner(conversationId, projection, response.revision);
        return response.draft === null;
    }

    #settleWithoutDelete(conversationId: string, projection: ComposerDraftWrite, revision: number): void {
        this.#recordRevision(conversationId, revision, false);
        this.#markAppliedForOwner(conversationId, projection, 0);
    }

    #markAppliedForOwner(conversationId: string, projection: ComposerDraftWrite, revision: number): void {
        if (this.#getOwnerConversationId() === conversationId) {
            this.#markApplied(projection, revision);
        }
    }

    #revisionConflict(): APIError {
        return new APIError(409, 'Conversation draft changed again during reconciliation', {
            code: 'conversation_draft_revision_conflict'
        });
    }
}

export { ComposerDraftPersister };
