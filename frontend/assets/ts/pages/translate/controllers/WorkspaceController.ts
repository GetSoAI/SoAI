/* SoAI - Translation workspace save and task lifecycle [frontend/assets/ts/pages/translate/controllers/WorkspaceController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { buildTranslationTaskId } from '@core/api/contracts/translationContracts.ts';
import { validWorkspaceLanguages, validWorkspaceSource, type TranslationWorkspace, type TranslationWorkspaceDraft } from '@core/api/contracts/translationWorkspaceContracts.ts';
import { LatestRequestController } from '@core/concurrency/latestRequest.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError, extractErrorCode } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { resolveHandledOperationCause } from '@core/operationErrorNotifier.ts';
import { createMutationRequestId } from '@core/mutations/mutationIdentity.ts';
import { confirmWorkspaceSubmission, eligibleWorkspaceDraft, isDefinitiveWorkspaceRejection, notifyWorkspaceOutcome, sameDraft, sameTranslationInput, type WorkspaceHost, type WorkspaceSubmission } from '@pages/translate/controllers/workspaceDomain.ts';
import { WorkspaceModelContextController } from '@pages/translate/controllers/WorkspaceModelContextController.ts';
import type { PendingDraft } from '@pages/translate/state/pendingDraftState.ts';

class WorkspaceController {
    readonly #host: WorkspaceHost;
    readonly models: WorkspaceModelContextController;
    readonly #workspaceRequest = new LatestRequestController();
    #write: Promise<boolean> | null = null;
    #read: { flight: Promise<boolean>; discard: boolean } | null = null;
    #refreshQueued = false;
    #compositionRefresh = false;
    #taskEvidence: { taskId: string; status: 'cancellation_acknowledged' | 'terminal' } | null = null;
    #pending: PendingDraft | null = null;
    #attemptedSave: PendingDraft | null = null;
    editRevision = 0;
    #submitRequest: WorkspaceSubmission | null = null;
    workspace: TranslationWorkspace | null = null;
    #busy = false;
    conflict = false;
    #storageWarning = false;
    retryNeeded = false;

    constructor(host: WorkspaceHost) {
        this.#host = host;
        this.models = new WorkspaceModelContextController(host);
    }

    get hasPendingDraft(): boolean {
        return this.#pending !== null;
    }

    get draft(): TranslationWorkspaceDraft | null {
        return this.#pending?.draft ?? this.workspace?.draft ?? null;
    }

    get output(): string | null {
        const { workspace, draft } = this;
        if (workspace === null || draft === null || !sameTranslationInput(draft, workspace.draft)) return null;
        return workspace.output;
    }

    get limit(): number {
        return this.workspace?.sourceLimitBytes ?? 0;
    }

    get canEdit(): boolean {
        return this.workspace !== null && this.workspace.taskId === null && !this.#busy && this.#submitRequest === null && !this.conflict && this.#host.canMutate();
    }

    get canStop(): boolean {
        return this.workspace?.taskId != null && !this.#busy && !this.cancellationRequested && !this.taskEnded && this.#host.canMutate();
    }

    get translating(): boolean {
        return this.workspace?.taskId != null || this.#submitRequest?.status === 'sending';
    }

    get cancellationRequested(): boolean {
        return this.workspace?.taskId != null && (this.#taskEvidence?.status === 'cancellation_acknowledged' || this.workspace.cancellationRequested);
    }

    get needsLanguageSelection(): boolean {
        return this.workspace !== null && this.draft !== null && !validWorkspaceLanguages(this.draft, this.workspace.languageCodes);
    }

    get canSubmit(): boolean {
        return this.canEdit && !this.needsLanguageSelection && !this.#host.isComposing() && !this.#compositionRefresh && eligibleWorkspaceDraft(this.draft, this.limit, this.models);
    }

    get taskEnded(): boolean {
        return this.#taskEvidence?.status === 'terminal';
    }

    async refreshTerminalTask(taskId: string): Promise<void> {
        if (this.workspace?.taskId === taskId && !this.taskEnded) {
            this.#taskEvidence = { taskId, status: 'terminal' };
            this.#host.render();
        }
        await this.refresh(true);
    }

    async reconcile(): Promise<void> {
        const [read] = await Promise.all([this.refresh(), this.models.refresh()]);
        if (read) await this.flush();
    }

    async finishComposition(): Promise<void> {
        if (this.#compositionRefresh && (await this.refresh(true))) await this.flush();
    }

    #deferForComposition(): boolean {
        if (!this.#host.isComposing()) return false;
        this.#compositionRefresh = true;
        return true;
    }

    async refresh(requireFresh = false): Promise<boolean> {
        if (!this.#host.current()) return false;
        if (this.#deferForComposition()) return false;
        if (requireFresh && this.#read !== null) this.#refreshQueued = true;
        while (this.#read !== null) {
            const read = this.#read;
            const result = await read.flight;
            if (this.#read !== null) continue;
            if (!this.#refreshQueued) return result;
        }
        this.#refreshQueued = false;
        return this.#startRead(false);
    }

    #startRead(discard: boolean): Promise<boolean> {
        const flight = this.#readWorkspace(discard).finally(() => {
            if (this.#read?.flight === flight) this.#read = null;
        });
        this.#read = { flight, discard };
        return flight;
    }

    async #readWorkspace(discard: boolean): Promise<boolean> {
        const accepted = await this.#workspaceRequest.runLatest(async (request) => {
            if (this.#write !== null) await this.#write;
            if (!request.isCurrent() || !this.#host.current()) return false;
            try {
                const workspace = await this.#host.api.translation.workspace.get({ signal: request.signal });
                if (!request.isCurrent() || !this.#host.current()) return false;
                if (workspace.userId !== this.#host.userId) throw new TypeError('Translation workspace account changed.');
                if (this.#deferForComposition()) return false;
                const submission = this.#submitRequest;
                let confirmation: string | Error | null = null;
                if (submission !== null && submission.status !== 'sending' && workspace.revision !== submission.revision) {
                    confirmation = await confirmWorkspaceSubmission(this.#host.api.translation, this.#host.userId, workspace, submission, request.signal);
                    if (!request.isCurrent() || !this.#host.current()) return false;
                    if (this.#deferForComposition()) return false;
                    if (!(confirmation instanceof Error) && this.#submitRequest === submission) this.#submitRequest = null;
                }
                if (discard) {
                    if (!this.#host.canMutate()) return false;
                    if (!this.#host.journal.clear()) {
                        this.#warnStorage();
                        return false;
                    }
                    this.#pending = null;
                    this.#attemptedSave = null;
                    this.conflict = false;
                }
                const attempted = this.#attemptedSave;
                this.#accept(workspace, attempted, typeof confirmation === 'string' && submission !== null && sameDraft(submission.draft, workspace.draft) ? confirmation : null);
                if (attempted !== null && workspace.revision !== attempted.revision) this.#attemptedSave = null;
                this.#compositionRefresh = false;
                if (this.taskEnded || (this.#pending === null && !this.conflict)) this.retryNeeded = this.taskEnded || (this.#submitRequest !== null && this.#submitRequest.status !== 'sending');
                if (confirmation instanceof Error) this.#failure(confirmation);
                return true;
            } catch (error) {
                if (request.isCurrent()) this.#failure(ensureError(error));
                return false;
            }
        });
        return accepted === true;
    }

    #accept(workspace: TranslationWorkspace, saved: PendingDraft | null, confirmedTask: string | null = null): void {
        if (workspace.userId !== this.#host.userId) throw new TypeError('Translation workspace account changed.');
        if (this.workspace === null) {
            try {
                this.#pending = this.#host.journal.read();
            } catch (error) {
                this.#warnStorage();
                this.#host.report(ensureError(error));
            }
        }
        notifyWorkspaceOutcome(this.#host.notify, this.workspace, workspace, confirmedTask);
        this.workspace = workspace;
        if (workspace.taskId !== this.#taskEvidence?.taskId || (this.#taskEvidence?.status === 'cancellation_acknowledged' && workspace.cancellationRequested)) this.#taskEvidence = null;
        const pending = this.#pending;
        if (pending !== null && workspace.revision !== pending.revision) {
            if (sameDraft(pending.draft, workspace.draft)) {
                this.#pending = null;
                this.conflict = false;
                if (!this.#host.journal.clear()) this.#warnStorage();
            } else if (saved !== null && sameDraft(saved.draft, workspace.draft)) {
                this.#store({ ...pending, revision: workspace.revision });
            } else {
                if (!this.conflict) this.#host.notify(i18n.t('translation.page.changed'), 'warning');
                this.conflict = true;
            }
        }
        this.#host.render();
    }

    #store(pending: PendingDraft): void {
        this.#pending = pending;
        if (this.#host.journal.write(pending)) this.#storageWarning = false;
        else this.#warnStorage();
    }

    #warnStorage(): void {
        if (this.#storageWarning) return;
        this.#storageWarning = true;
        this.#host.notify(i18n.t('translation.page.unsaved'), 'warning');
    }

    edit(draft: TranslationWorkspaceDraft): boolean {
        if (this.workspace === null || !this.canEdit || this.#host.isComposing()) return false;
        if (!validWorkspaceSource(draft.text, this.limit)) {
            this.#host.notify(i18n.t('translation.page.invalidText'), 'error');
            return false;
        }
        if (this.draft !== null && sameDraft(draft, this.draft)) return false;
        this.#store({ revision: this.workspace.revision, draft });
        this.editRevision += 1;
        this.retryNeeded = false;
        this.#host.render();
        return true;
    }

    async flush(): Promise<boolean> {
        if (this.#write === null && this.#attemptedSave !== null && this.#pending !== null && !this.conflict && this.#host.canMutate()) {
            if (!(await this.refresh(true))) return false;
        }
        while (this.#pending !== null && !this.needsLanguageSelection && !this.conflict && !this.#compositionRefresh && !this.#host.isComposing() && this.#read?.discard !== true && this.workspace?.taskId == null && this.#host.canMutate()) {
            const flight = this.#write ?? this.#save(this.#attemptedSave ?? this.#pending);
            this.#write = flight;
            try {
                if (!(await flight)) return false;
            } finally {
                if (this.#write === flight) this.#write = null;
            }
        }
        return this.#pending === null && !this.conflict;
    }

    async #save(pending: PendingDraft): Promise<boolean> {
        this.#workspaceRequest.invalidate();
        this.#attemptedSave = pending;
        try {
            const saved = await this.#host.api.translation.workspace.save(this.#host.userId, pending.revision, pending.draft, { signal: this.#host.signal });
            if (!this.#host.current()) return false;
            this.#accept(saved, pending);
            this.#attemptedSave = null;
            this.retryNeeded = false;
            return true;
        } catch (error) {
            const failure = ensureError(error);
            if (isDefinitiveWorkspaceRejection(failure)) this.#attemptedSave = null;
            this.#failure(failure);
            return false;
        }
    }

    async loadSaved(): Promise<void> {
        if (!this.conflict || !this.#host.canMutate() || this.#host.isComposing() || this.#read?.discard === true) return;
        await this.#startRead(true);
    }

    async submit(): Promise<void> {
        if (!this.canSubmit && !this.canRetrySubmission) return;
        this.#busy = true;
        this.#host.render();
        try {
            if (!(await this.flush()) || !this.#host.canMutate()) return;
            const workspace = this.workspace;
            let submission = this.#submitRequest;
            if (submission === null) {
                const runtimeId = this.models.value?.runtimeId;
                if (!workspace?.revision || !runtimeId || workspace.taskId !== null || this.conflict || !eligibleWorkspaceDraft(workspace.draft, this.limit, this.models)) return;
                submission = { requestId: createMutationRequestId(), revision: workspace.revision, runtimeId, draft: workspace.draft, status: 'sending' };
            }
            if (workspace?.revision !== submission.revision) return;
            submission = { ...submission, status: 'sending' };
            this.#submitRequest = submission;
            this.#host.render();
            const receipt = await this.#host.api.translation.workspace.submit(this.#host.userId, submission.revision, submission.draft, submission, { signal: this.#host.signal });
            if (!this.#host.current()) return;
            if (receipt.taskId !== buildTranslationTaskId(this.#host.userId, submission.requestId)) throw new TypeError('Translation receipt does not match the workspace request.');
            this.#submitRequest = { ...submission, status: 'accepted' };
        } catch (error) {
            const failure = ensureError(error);
            if (isDefinitiveWorkspaceRejection(failure)) {
                this.#submitRequest = null;
                await this.models.refresh();
            } else if (this.#submitRequest !== null) this.#submitRequest = { ...this.#submitRequest, status: 'unconfirmed' };
            this.#failure(failure);
        } finally {
            try {
                await this.refresh(true);
            } finally {
                this.#busy = false;
                this.#host.render();
            }
        }
    }

    get canRetrySubmission(): boolean {
        return !this.needsLanguageSelection && this.#submitRequest?.status === 'unconfirmed' && this.workspace?.revision === this.#submitRequest.revision && !this.#busy && !this.#host.isComposing() && this.#host.canMutate();
    }

    async stop(): Promise<void> {
        const taskId = this.workspace?.taskId;
        if (!taskId || !this.canStop) return;
        this.#busy = true;
        this.#host.render();
        try {
            await this.#host.api.system.cancelTask(taskId);
            if (this.#host.current() && this.workspace?.taskId === taskId && !this.taskEnded) this.#taskEvidence = { taskId, status: 'cancellation_acknowledged' };
        } catch (error) {
            await this.refresh(true);
            if (this.workspace?.taskId === taskId && !this.cancellationRequested && !this.taskEnded) this.#failure(ensureError(error));
            return;
        } finally {
            this.#busy = false;
            this.#host.render();
        }
        await this.refresh(true);
    }

    dispose(): void {
        this.models.dispose();
        this.#workspaceRequest.invalidate();
    }

    #failure(error: Error): void {
        if (!this.#host.current() || isAbortError(error)) return;
        this.retryNeeded = true;
        const code = extractErrorCode(error);
        if (code === 'translation_workspace_conflict' || code === 'translation_workspace_busy') {
            if (!this.conflict) this.#host.notify(i18n.t('translation.page.changed'), 'warning');
            this.conflict = this.#pending !== null;
        } else {
            this.#host.notify(resolveHandledOperationCause(error) ?? i18n.t('translation.page.retry'), 'error');
            this.#host.report(error);
        }
        this.#host.render();
    }
}

export { WorkspaceController };
