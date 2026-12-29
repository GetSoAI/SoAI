/* SoAI - Private draft ownership and send settlement [frontend/assets/ts/features/chat/composerdraft/PeopleComposerController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ChangeNotificationSource } from '@core/primitives/changeNotificationSource.ts';
import { createDeferred, type Deferred } from '@core/runtime/deferred.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { DRAFT_SAVE_DEBOUNCE_MS } from '@features/chat/composerdraft/ComposerDraftDebounce.ts';
import { composerTextTooLong } from '@features/chat/composerdraft/composerDraftEntryProjection.ts';
import { wallClockMs } from '@core/time/clock.ts';
import { ComposerDraftOwnershipState } from '@features/chat/composerdraft/ComposerDraftOwnershipState.ts';
import { ComposerDraftRevisionState } from '@features/chat/composerdraft/ComposerDraftRevisionState.ts';
import { ComposerDraftSaveChain } from '@features/chat/composerdraft/composerDraftSaveChain.ts';
import { PEOPLE_FILE_LIMIT, type PeopleMessage } from '@core/api/contracts/peopleChat.ts';
import { APIError, isNetworkError } from '@core/apiError.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { showUnsavedChangesConfirmation } from '@core/modals/unsavedChangesConfirmation.ts';
import { bindReadOnlyClear, PeopleUpload, savePeopleDraft, PeopleSubmission } from '@features/chat/composerdraft/peopleDraftPersistence.ts';
import { TimeoutTimer } from '@core/timers/timeoutTimer.ts';

import type { PeopleComposerHost } from '@features/chat/composerdraft/peopleComposerHost.ts';

class PeopleComposerController {
    readonly #host: PeopleComposerHost;
    readonly #timer = new TimeoutTimer(DRAFT_SAVE_DEBOUNCE_MS, () => terminateHandledPromise(this.flush().catch((error) => this.#host.failed(ensureError(error)))));
    readonly #revisions: ComposerDraftRevisionState;
    readonly #ownership: ComposerDraftOwnershipState;
    get #revision(): number {
        return this.#revisions.get(this.#host.threadId);
    }
    set #revision(revision: number) {
        this.#revisions.observe(this.#host.threadId, revision);
    }
    get hasUnsavedChanges(): boolean {
        return !this.#host.signal.aborted && (this.#operation !== null || this.#dirty || this.#conflict || this.#chain.hasPending(this.#host.threadId));
    }
    get #dirty(): boolean {
        return this.#host.input.value !== this.#saved || this.#filesChanged;
    }
    #blocked(body = this.#host.input.value): boolean {
        return this.#host.input.disabled || this.#host.input.readOnly || this.#unavailable || this.#conflict || composerTextTooLong(body);
    }
    get generation(): number {
        return this.#ownership.snapshot().mutationToken;
    }
    #bootId = '';
    #saved = '';
    #files: PeopleMessage['files'] = [];
    readonly filesChanged = new ChangeNotificationSource();
    get files(): Readonly<PeopleMessage['files']> {
        return this.#files;
    }
    #filesChanged = false;

    get #unavailable(): boolean {
        return this.#files.some((file) => file.name === null);
    }
    #operation: Deferred<void> | null = null;
    readonly #chain = new ComposerDraftSaveChain();
    readonly #submission: PeopleSubmission;
    readonly #upload: PeopleUpload;
    #conflict = false;
    #warning = '';

    constructor(host: PeopleComposerHost) {
        this.#host = host;
        this.#submission = new PeopleSubmission(host);
        this.#upload = new PeopleUpload(host);
        this.#ownership = new ComposerDraftOwnershipState(host.threadId);
        this.#revisions = new ComposerDraftRevisionState(host.showNotification);
        host.signal.addEventListener('abort', () => this.#timer.stop(), { once: true });
        bindReadOnlyClear(host, async () => {
            if (this.hasUnsavedChanges || this.#submission.pending || !host.input.readOnly) return;
            await this.#operate(async () => {
                if (!(await showUnsavedChangesConfirmation({ owner: host.owner })) || host.signal.aborted || !host.input.readOnly) return;
                const revision = await savePeopleDraft(host, this.#bootId, this.#revision, '', []);
                if (revision === null) return this.#markConflict();
                if (!host.signal.aborted) {
                    this.#revision = revision;
                    this.#clearCommittedDraft(this.generation);
                }
            });
        });
        host.input.addEventListener(
            'input',
            () => {
                this.#ownership.noteMutation();
                host.inputChanged(host.input);
                this.#syncControls();
                if (!this.#operation) this.#timer.start();
            },
            { signal: host.signal }
        );
    }

    setWritable(writable: boolean): void {
        const input = this.#host.input;
        input.disabled = !this.#bootId || this.#host.removing?.() === true;
        input.readOnly = !writable;
        this.#syncControls();
    }
    get hasText(): boolean {
        return Boolean(this.#host.input.value.trim());
    }
    get canSend(): boolean {
        return !this.#blocked() && !this.#operation && !this.#upload.pending && (this.#submission.pending ? !this.#dirty : this.hasText || this.#files.length > 0);
    }
    #syncControls(): void {
        this.#host.send.disabled = !this.canSend;
        const warning = composerTextTooLong(this.#host.input.value) ? i18n.t('chat.draft.tooLong') : this.#unavailable ? i18n.t('chat.attachments.unavailableReupload') : '';
        if (warning && warning !== this.#warning) this.#host.showNotification(warning, 'warning');
        this.#warning = warning;
    }

    async #append(upload: PeopleMessage['files'][number]): Promise<void> {
        this.#files = [...this.#files, upload];
        this.#filesChanged = true;
        this.#ownership.noteMutation();
        this.filesChanged.notify();
        await this.#save();
    }

    async transfer(files: File[], remove?: string): Promise<void> {
        const host = this.#host;
        if (host.input.disabled || this.#operation !== null || this.#conflict || this.#submission.pending || (!remove && this.#blocked()) || files.length + this.#files.length > PEOPLE_FILE_LIMIT) return host.showNotification(i18n.t('chat.attachments.notReadyToSend'), 'warning');
        await this.#operate(async () => {
            await this.#chain.wait(this.#host.threadId);
            if (host.signal.aborted || this.#conflict) return;
            if (remove && this.#files.some((file) => file.id === remove)) {
                this.#revision = await host.api.withdraw(host.threadId, this.#bootId, this.#revision, remove, host.signal);
                if (host.signal.aborted) return;
                this.#upload.saved([remove], this.#revision);
                this.#files = this.#files.filter((file) => file.id !== remove);
                this.filesChanged.notify();
            }
            for (const file of files) {
                if (this.#blocked()) return;
                const upload = await this.#upload.stage(this.#bootId, this.#revision, file);
                if (host.signal.aborted) return;
                await this.#append(upload);
                if (this.#conflict || host.signal.aborted) return;
            }
        });
    }

    async load(bootId: string, writable: boolean): Promise<void> {
        const host = this.#host;
        const restarting = Boolean(this.#bootId && this.#bootId !== bootId);
        if (restarting) {
            this.#timer.stop();
            await this.#operation?.promise;
            await this.#chain.wait(host.threadId);
        }
        const generation = this.generation;
        const operation = this.#operation;
        const snapshot = await this.#submission.snapshot();
        const { draft } = snapshot;
        if (host.signal.aborted) return;
        if ((!restarting && this.generation !== generation) || this.#operation !== operation || (draft.revision < this.#revision && this.#bootId === bootId)) return;
        if (draft.bootId !== bootId) throw new Error('Private session changed.');
        if (bootId !== this.#bootId) this.#revisions.discard(host.threadId);
        const pending = this.#submission.pending;
        if (pending && snapshot.accepted && snapshot.unresolved?.clientRequestId === pending.requestId) this.#clearCommittedDraft(pending.generation);
        this.#upload.restore(draft);
        this.#submission.restore(snapshot, generation);
        this.#bootId = bootId;
        this.#revision = draft.revision;
        const preserve = !operation && this.#dirty;
        this.#saved = draft.body;
        if (preserve) {
            if (pending && snapshot.accepted && draft.revision === pending.revision + 1 && !draft.body && !draft.files.length) this.#timer.start();
            else this.#markConflict();
            this.setWritable(writable);
            return;
        }
        this.#conflict = false;
        this.#revisions.record(host.threadId, this.#revision, false);
        this.#files = draft.files;
        this.#filesChanged = false;
        this.filesChanged.notify();
        host.input.value = draft.body;
        host.inputChanged(host.input);
        this.setWritable(writable);
    }

    async reconcile(revision: number, refresh = false): Promise<void> {
        await this.#chain.wait(this.#host.threadId);
        const host = this.#host;
        if (host.signal.aborted || host.input.disabled || revision < this.#revision || this.#operation !== null || this.#conflict || !this.#bootId) return;
        if (revision !== this.#revision) return this.load(this.#bootId, !host.input.readOnly);
        if (this.#filesChanged) return;
        if (!this.#submission.pending && !host.input.readOnly && this.#files.length < PEOPLE_FILE_LIMIT && this.#upload.pending) {
            return this.#operate(async () => {
                const upload = await this.#upload.recover(this.#bootId, this.#revision);
                if (host.signal.aborted) return;
                if (this.#files.some((file) => file.id === upload.id)) this.#upload.saved([upload.id], this.#revision);
                else await this.#append(upload);
            });
        }
        if (this.#files.some((file) => file.name && (refresh || (file.expires !== null && file.expires <= wallClockMs())))) await this.#refreshFiles();
    }

    async #refreshFiles(): Promise<void> {
        const host = this.#host;
        const operation = this.#operation;
        const draft = await host.api.draft(host.threadId, host.signal);
        if (host.signal.aborted || draft.revision !== this.#revision || draft.bootId !== this.#bootId || this.#operation !== operation || this.#filesChanged) return;
        if (this.#files.some((file, index) => file.name && draft.files[index]?.id === file.id && !draft.files[index]?.name)) {
            this.#files = draft.files;
            this.filesChanged.notify();
            this.setWritable(!host.input.readOnly);
        }
    }

    #markConflict(): void {
        this.#conflict = true;
        this.#syncControls();
        this.#revisions.record(this.#host.threadId, this.#revision, true);
    }

    async #save(body = this.#host.input.value): Promise<void> {
        const host = this.#host;
        if (host.signal.aborted || this.#blocked(body)) return;
        if (body === this.#saved && !this.#filesChanged) return;
        const files = this.#files.map((file) => file.id);
        const revision = await savePeopleDraft(host, this.#bootId, this.#revision, body, files, this.#submission.pending?.requestId);
        if (host.signal.aborted) return;
        if (revision === null) {
            if (!this.#submission.pending) return this.#markConflict();
            await this.load(this.#bootId, !host.input.readOnly);
            if (!this.#submission.pending && !this.#conflict && this.#dirty) await this.#save();
            return;
        }
        this.#revision = revision;
        this.#upload.saved(files, revision);
        this.#saved = body;
        this.#filesChanged = false;
        if (this.#submission.pending) {
            this.revoke();
            this.#syncControls();
            host.showNotification(i18n.t('chat.people.failed'), 'error');
        }
    }

    async #operate<T>(action: () => Promise<T>): Promise<T> {
        this.#operation = createDeferred();
        this.#timer.stop();
        this.#syncControls();
        try {
            return await action();
        } finally {
            this.#operation.resolve();
            this.#operation = null;
            if (!this.#host.signal.aborted) {
                this.#syncControls();
                if (this.#dirty && !this.#blocked()) this.#timer.start();
            }
        }
    }

    async flush(): Promise<void> {
        if (this.#operation) await this.#operation.promise;
        this.#timer.stop();
        await this.#chain.enqueue(this.#host.threadId, () => this.#save());
    }

    revoke(): void {
        this.#submission.settle();
    }

    async prepareToLeave(): Promise<boolean> {
        await this.flush();
        if (!this.hasUnsavedChanges) return true;
        const host = this.#host;
        if (this.#operation || this.#chain.hasPending(host.threadId) || !this.#blocked()) return false;
        const generation = this.generation;
        await this.#operate(async () => {
            if (!(await showUnsavedChangesConfirmation({ owner: host.owner })) || generation !== this.generation || host.signal.aborted) return;
            await this.load(this.#bootId, !host.input.readOnly);
        });
        return !this.hasUnsavedChanges;
    }

    #clearCommittedDraft(generation: number): void {
        this.#saved = '';
        this.#files = [];
        this.#filesChanged = false;
        this.filesChanged.notify();
        if (generation === this.generation) {
            this.#host.input.value = '';
            this.#host.inputChanged(this.#host.input);
        }
    }

    async submit(): Promise<void> {
        const host = this.#host;
        if (host.signal.aborted || !this.canSend) return;
        const generation = this.generation;
        const body = host.input.value;
        const sent = await this.#operate(async () => {
            try {
                await this.#chain.wait(this.#host.threadId);
                if (host.signal.aborted || host.input.readOnly || this.#conflict) return;
                if (!this.#submission.pending) {
                    await this.#save(body);
                    if (this.#conflict || host.signal.aborted || host.input.readOnly) return;
                }
                const pending = await this.#submission.send(this.#bootId, this.#revision, generation);
                if (host.signal.aborted) return;
                this.#revision = pending.revision + 1;
                this.#clearCommittedDraft(pending.generation);
                return true;
            } catch (error) {
                const failure = ensureError(error);
                if (host.signal.aborted) return;
                if (failure instanceof APIError && failure.status >= 400 && failure.status < 500) {
                    this.revoke();
                    if (failure.status === 404 && this.#files.length) {
                        await this.#refreshFiles();
                        if (this.#unavailable) return;
                    }
                    if (failure.status === 409) return this.#markConflict();
                }
                if (this.#submission.pending && (isNetworkError(failure) || failure instanceof APIError)) {
                    host.showNotification(i18n.t('chat.people.awaiting'), 'warning');
                    return;
                }
                throw failure;
            }
        });
        if (sent) await host.refresh();
    }
}

export { PeopleComposerController };
