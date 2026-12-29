/* SoAI - Private draft writes and ambiguous receipt recovery [frontend/assets/ts/features/chat/composerdraft/peopleDraftPersistence.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { UnavailablePeopleUpload } from '@core/api/contracts/peopleChat.ts';
import { APIError, isNetworkError } from '@core/apiError.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { executeMutationWithClockRecovery } from '@core/mutations/mutationExecution.ts';
import { createMutationRequestId } from '@core/mutations/mutationIdentity.ts';
import { PeopleAdmission } from '@features/chat/conversationinputs/conversationInputAdmissionStorage.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { i18n } from '@core/i18n/index.ts';
import type { PeopleComposerHost } from '@features/chat/composerdraft/peopleComposerHost.ts';

const ambiguous = (failure: Error): boolean => isNetworkError(failure) || (failure instanceof APIError && (failure.status >= 500 || failure.code === 'database_timeout'));

const savePeopleDraft = async (host: PeopleComposerHost, bootId: string, revision: number, body: string, files: string[], pendingRequestId?: string): Promise<number | null> => {
    try {
        return await host.api.save(host.threadId, bootId, revision, body, files, { signal: host.signal });
    } catch (error) {
        const failure = ensureError(error);
        if (host.signal.aborted || (!ambiguous(failure) && !(failure instanceof APIError && failure.status === 409))) throw failure;
        if (pendingRequestId && failure instanceof APIError && failure.status === 409) return null;
        const current = await host.api.draft(host.threadId, host.signal);
        if (current.bootId !== bootId) return null;
        if (current.revision === revision) throw failure;
        if (current.revision !== revision + 1 || current.body !== body || current.files.length !== files.length || !current.files.every((file, index) => file.id === files[index])) return null;
        if (pendingRequestId && !body && !files.length && (await host.api.receipt(host.threadId, pendingRequestId, host.signal)).messages.length) return null;
        return current.revision;
    }
};

type UploadResult = ReturnType<PeopleComposerHost['api']['upload']>;

class PeopleUpload {
    readonly #admission: PeopleAdmission;

    constructor(private readonly host: PeopleComposerHost) {
        this.#admission = new PeopleAdmission(host.viewer.id, host.threadId, 'upload');
    }

    restore(draft: Awaited<ReturnType<PeopleComposerHost['api']['draft']>>): void {
        for (const file of draft.files) this.#admission.confirm(file.id);
        if (this.#admission.read()) return;
        for (const id of draft.stagedIds) {
            const pending = this.#admission.read(id);
            if (pending && pending.bootId === draft.bootId && pending.revision === draft.revision) {
                this.#admission.retain(pending);
                return;
            }
        }
    }

    get pending(): boolean {
        return this.#admission.read() !== null;
    }

    saved(ids: string[], revision: number): void {
        for (const id of ids) this.#admission.confirm(id);
        const pending = this.#admission.read();
        if (pending && pending.revision + 1 === revision) this.#admission.retain({ ...pending, revision });
    }

    async recover(bootId: string, revision: number): UploadResult {
        const pending = this.#admission.read();
        if (!pending) throw new Error('Missing private upload identity.');
        if (pending.bootId !== bootId || pending.revision !== revision) {
            this.#admission.settle(pending.clientRequestId);
            throw new Error('The initiating private draft changed during upload.');
        }
        return this.#transfer(bootId, revision, pending.clientRequestId);
    }

    stage(bootId: string, revision: number, file: File): UploadResult {
        if (this.pending) throw new Error('A private upload is awaiting confirmation.');
        const requestId = createMutationRequestId();
        this.#admission.retain({ clientRequestId: requestId, bootId, revision });
        return this.#transfer(bootId, revision, requestId, file);
    }

    async #transfer(bootId: string, revision: number, requestId: string, file?: File): UploadResult {
        const { api, signal, threadId } = this.host;
        let attempts = 0;
        let receipt;
        if (file) {
            try {
                receipt = await executeMutationWithClockRecovery(
                    (id) => {
                        attempts++;
                        return api.upload(threadId, bootId, id, file, signal);
                    },
                    { requestId }
                );
            } catch (error) {
                const failure = ensureError(error);
                if (signal.aborted) throw failure;
                if (attempts === 1 && !ambiguous(failure)) {
                    this.#admission.settle(requestId);
                    throw failure;
                }
            }
        }
        if (!receipt) {
            try {
                receipt = await api.uploadReceipt(threadId, bootId, requestId, signal);
            } catch (error) {
                const failure = ensureError(error);
                if (failure instanceof UnavailablePeopleUpload || (failure instanceof APIError && (failure.code === 'identity_time_skew' || failure.code === 'mutation_identity_expired'))) this.#admission.settle(requestId);
                throw failure;
            }
        }
        this.#admission.ready(receipt.id, { clientRequestId: requestId, bootId, revision });
        return receipt;
    }
}

const bindReadOnlyClear = (host: PeopleComposerHost, clear: () => Promise<void>): void => {
    const input = host.input;
    input.addEventListener(
        'keydown',
        (event) => {
            if (!input.readOnly || !input.value || input.selectionStart !== 0 || input.selectionEnd !== input.value.length || (event.key !== 'Delete' && event.key !== 'Backspace')) return;
            event.preventDefault();
            terminateHandledPromise(clear().catch((error) => host.failed(ensureError(error))));
        },
        { signal: host.signal }
    );
};

class PeopleSubmission {
    readonly #admission: PeopleAdmission;
    #pending: { requestId: string; revision: number; generation: number } | null = null;

    constructor(private readonly host: PeopleComposerHost) {
        this.#admission = new PeopleAdmission(host.viewer.id, host.threadId);
    }

    get pending() {
        return this.#pending;
    }

    async snapshot(): Promise<{ draft: Awaited<ReturnType<PeopleComposerHost['api']['draft']>>; unresolved: ReturnType<PeopleAdmission['read']>; accepted: boolean }> {
        const { api, threadId, signal } = this.host;
        const unresolved = this.#admission.read();
        let receipt = unresolved ? await api.receipt(threadId, unresolved.clientRequestId, signal) : null;
        const draft = await api.draft(threadId, signal);
        if (unresolved && !receipt?.messages.length && (unresolved.bootId !== draft.bootId || unresolved.revision !== draft.revision)) {
            receipt = await api.receipt(threadId, unresolved.clientRequestId, signal);
        }
        return { draft, unresolved, accepted: Boolean(receipt?.messages.length) };
    }

    restore(snapshot: Awaited<ReturnType<PeopleSubmission['snapshot']>>, generation: number): void {
        const { unresolved, draft, accepted } = snapshot;
        const previousRequestId = this.#pending?.requestId;
        this.#pending = null;
        if (!unresolved) return;
        const requestId = unresolved.clientRequestId;
        if (!accepted && unresolved.bootId === draft.bootId && unresolved.revision === draft.revision) {
            this.#pending = { requestId, revision: draft.revision, generation };
            if (requestId !== previousRequestId) this.host.showNotification(i18n.t('chat.people.awaiting'), 'warning');
        } else {
            this.#admission.settle(requestId);
            if (!accepted) this.host.showNotification(i18n.t('chat.people.failed'), 'error');
        }
    }

    settle(): void {
        if (this.#pending) this.#admission.settle(this.#pending.requestId);
        this.#pending = null;
    }

    async send(bootId: string, revision: number, generation: number): Promise<NonNullable<PeopleSubmission['pending']>> {
        const { api, threadId, signal } = this.host;
        if (!this.#pending) {
            const requestId = createMutationRequestId();
            this.#admission.retain({ clientRequestId: requestId, bootId, revision });
            this.#pending = { requestId, revision, generation };
        } else {
            this.#pending.generation = generation;
        }
        const pending = this.#pending;
        const { requestId } = pending;
        const result = await executeMutationWithClockRecovery((id) => api.send(threadId, bootId, id, pending.revision, signal), { requestId }).catch(async (error) => {
            if (signal.aborted || !ambiguous(ensureError(error))) throw error;
            const receipt = await api.receipt(threadId, requestId, signal).catch((receiptError) => {
                if (receiptError instanceof APIError && receiptError.status === 404) throw error;
                throw receiptError;
            });
            if (!receipt.messages.length) throw error;
            return receipt;
        });
        if (result.messages.length !== 1 || result.thread.bootId !== bootId) throw new Error('Missing send confirmation.');
        this.settle();
        return pending;
    }
}

export { bindReadOnlyClear, PeopleUpload, savePeopleDraft, PeopleSubmission };
