/* SoAI - Studio submission, translation and admission recovery [frontend/assets/ts/pages/studio/controllers/SubmissionController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioImageRequest } from '@core/api/contracts/studioContracts.ts';
import { APIError } from '@core/apiError.ts';
import { readApiErrorDetail } from '@core/api/errorPayloads.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { createMutationRequestId, recoverMutationIdentityTimeSkew } from '@core/mutations/mutationIdentity.ts';
import { createDeferred } from '@core/runtime/deferred.ts';
import { monotonicEpochMs } from '@core/time/clock.ts';
import { waitForTimerDelay } from '@core/concurrency/timerDelay.ts';
import type { StreamActionResult } from '@core/realtime/streammanager/types.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioDraft, StudioFailure, StudioJob, StudioSubmissionInput } from '@pages/studio/contracts/sessionDomain.ts';
import { isTaskTerminal, studioFailureFromApiError, UPSCALER_UNAVAILABLE_REASON } from '@pages/studio/mappers/jobStatusDomain.ts';
import { createJob, type JobsController } from '@pages/studio/controllers/JobsController.ts';
import { advancedSeed, captureSubmission } from '@pages/studio/services/requestBuilderDomain.ts';
import { StudioTranslationPreparation } from '@pages/studio/services/translationPreparationDomain.ts';
import type { StudioMutationReceipts } from '@pages/studio/state/mutationReceiptsState.ts';
import { isStudioMutationUncertain, isTransientStudioFailure, studioRetryDelayMs } from '@pages/studio/services/recoveryPolicyDomain.ts';
import { rememberStudioModel } from '@pages/studio/state/preferencesState.ts';
import { draftModelId } from '@pages/studio/state/selectorsDomain.ts';

const ADMISSION_ATTEMPTS = 5;
const STALE_RUNTIME_REASON = 'stale_runtime_context';

interface SubmissionHooks {
    readonly receipts: StudioMutationReceipts;
    readonly jobs: JobsController;
    trackTranslation(taskId: string): StreamActionResult;
    canSubmit(): boolean;
    runtimeId(): string | null;
    translationRuntimeId(): string | null;
    translationLabel(id: string): string;
    show(job: StudioJob): void;
    remove(job: StudioJob): void;
    patch(job: StudioJob): void;
    preparing(text: string | null): void;
    seedAdvanced(): void;
    seedPendingChanged(): void;
    refreshCatalog(): Promise<string | null>;
}

class SubmissionController {
    readonly #host: StudioPageHost;
    readonly #hooks: SubmissionHooks;
    readonly #translation: StudioTranslationPreparation;
    readonly #recovering = new Set<string>();
    readonly #submitting = new Set<string>();
    readonly #seedAdvances = new WeakMap<StudioJob, () => void>();
    #seedPending = false;

    constructor(host: StudioPageHost, hooks: SubmissionHooks) {
        this.#host = host;
        this.#hooks = hooks;
        this.#translation = new StudioTranslationPreparation(host, hooks);
    }

    stopTranslation(): void {
        this.#translation.stop();
    }

    get seedPending(): boolean {
        return this.#seedPending;
    }

    async generate(): Promise<StudioJob | null> {
        if (this.#seedPending || !this.#hooks.canSubmit()) return null;
        const { state } = this.#host;
        const captured = captureSubmission(state);
        if (captured === null) return null;
        const { request, local } = captured;
        const advanceSeed = this.#captureSeedAdvance(local, state.draft);
        this.#seedPending = advanceSeed !== undefined;
        try {
            if (this.#seedPending) this.#hooks.seedPendingChanged();
            const translationModel = state.draft.translate ? state.draft.translateModel : null;
            if (request.operation === 'image_upscale' || translationModel === null) return await this.submit(local, advanceSeed);
            const runtimeId = this.#hooks.translationRuntimeId();
            if (runtimeId === null) {
                this.#host.feedback.error(i18n.t('studio.translate.failed'));
                return null;
            }
            const negative = request.parameters['negative_prompt'];
            return await this.#translation.run(request.prompt, typeof negative === 'string' ? negative : '', translationModel, runtimeId, (translated) => {
                const parameters = translated.negative === null ? request.parameters : { ...request.parameters, 'negative_prompt': translated.negative };
                local.usedPrompt = translated.positive;
                local.translatedWith = this.#hooks.translationLabel(translationModel);
                return this.submit({ ...local, request: { ...request, prompt: translated.positive, parameters, translation: translated.reference } }, advanceSeed);
            });
        } finally {
            if (advanceSeed !== undefined) {
                this.#seedPending = false;
                if (this.#host.isCurrent()) this.#hooks.seedPendingChanged();
            }
        }
    }

    #captureSeedAdvance(local: StudioSubmissionInput, owner: StudioDraft): (() => void) | undefined {
        const { state } = this.#host;
        const { request, draft } = local;
        const seed = request.parameters['image_seed'];
        if (typeof seed !== 'string' || draft?.seedMode !== 'increment') return undefined;
        const next = advancedSeed(seed, local.count);
        if (next === null) return undefined;
        const revision = state.seedSequence.value;
        return () => {
            if (state.draft !== owner || state.mode !== local.mode || draftModelId(state) !== request.model || !state.seedSequence.isActive(revision) || owner.seedMode !== draft.seedMode || owner.seed !== draft.seed) return;
            state.seedSequence.invalidate();
            state.draftSequence.invalidate();
            owner.seed = next;
            this.#hooks.seedAdvanced();
        };
    }

    recover(retryJob: StudioJob | null = null): void {
        if (retryJob === null) this.#translation.recover();
        const receipts = this.#hooks.receipts;
        for (const { requestId, taskIds } of receipts.list('submission')) {
            const [taskId] = taskIds;
            if (taskId === undefined || this.#recovering.has(requestId) || this.#submitting.has(requestId) || (retryJob !== null && retryJob.key !== requestId)) continue;
            this.#recovering.add(requestId);
            this.#host.run('StudioRecoverSubmission', async (signal) => {
                try {
                    const detail = await this.#host.api.studio.get(taskId, { signal });
                    if (!this.#host.isCurrent() || signal.aborted) return;
                    if (detail.taskId !== taskId) throw new TypeError('Studio returned a different submission task identity');
                    const local = this.#hooks.jobs.byKey(requestId);
                    if (local !== null) this.#accepted(local, taskId, true);
                    else {
                        const recovered = this.#hooks.jobs.ensureForTask(detail);
                        if (recovered !== null) this.#hooks.show(recovered);
                    }
                    this.#hooks.jobs.refresh(taskId);
                    receipts.forget(requestId);
                } catch (error) {
                    if (!this.#host.isCurrent() || signal.aborted) return;
                    const local = retryJob?.local;
                    if (error instanceof APIError && error.status === 404 && retryJob !== null && local != null && this.#hooks.canSubmit()) {
                        local.phase = 'checking';
                        local.settledAt = null;
                        this.#hooks.patch(retryJob);
                        await this.#admit(retryJob, local.request, requestId);
                    } else {
                        const pending = this.#hooks.jobs.byKey(requestId);
                        if (pending !== null) this.#unconfirmed(pending);
                        else this.#host.feedback.warning(i18n.t('studio.errors.unconfirmed'));
                        if (!(error instanceof APIError) || error.status !== 404) this.#host.feedback.handle(ensureError(error), 'StudioRecoverSubmission', { severity: 'warn' });
                    }
                } finally {
                    this.#recovering.delete(requestId);
                }
            });
        }
    }

    async submit(local: StudioSubmissionInput, advanceSeed?: () => void): Promise<StudioJob | null> {
        if (!this.#hooks.canSubmit()) return null;
        if (local.request.operation !== 'image_upscale') this.#rememberModel(local.request.model);
        const requestId = createMutationRequestId();
        const receipts = this.#hooks.receipts;
        const taskId = receipts.submissionTaskId(requestId);
        if (!receipts.add({ type: 'submission', requestId, taskIds: [taskId] })) this.#host.feedback.warning(i18n.t('studio.results.storageUnavailable'));
        const job = createJob(requestId, { local: { ...local, phase: 'submitting', error: null, operation: local.request.operation, modelId: local.request.model, fromChat: false, submittedAt: monotonicEpochMs(), settledAt: null } });
        if (advanceSeed !== undefined) this.#seedAdvances.set(job, advanceSeed);
        this.#hooks.jobs.add(job);
        this.#hooks.show(job);
        const receipt = createDeferred<void>();
        this.#submitting.add(requestId);
        this.#hooks.jobs.trackReceipt(taskId, receipt.promise);
        try {
            return await this.#admit(job, local.request, requestId);
        } finally {
            this.#submitting.delete(requestId);
            receipt.resolve();
        }
    }

    #rememberModel(model: string): void {
        const { state, storage } = this.#host;
        rememberStudioModel(storage, model);
        if (state.draft.modelId === model) state.draft.rememberedModelId = null;
    }

    async #admit(job: StudioJob, request: StudioImageRequest, requestId: string): Promise<StudioJob | null> {
        let runtimeId = this.#hooks.runtimeId();
        let refreshed = false;
        const local = job.local;
        if (local === null) return null;
        let ambiguous = local.error?.code === 'unknown';
        if (runtimeId === null) {
            if (ambiguous) return this.#unconfirmed(job);
            this.#hooks.receipts.forget(requestId);
            return this.#reject(job, { code: STALE_RUNTIME_REASON, message: i18n.t('studio.errors.runtime.action') });
        }
        const signal = this.#host.signal();
        for (let attempt = 0; attempt < ADMISSION_ATTEMPTS; attempt += 1) {
            if (signal.aborted || !this.#hooks.canSubmit()) return null;
            try {
                const receipt = await this.#host.api.studio.submit(request, { requestId, runtimeId }, { signal });
                if (!this.#host.isCurrent()) return null;
                if (receipt.taskId !== this.#hooks.receipts.submissionTaskId(requestId)) throw new TypeError('Studio returned a different submission task identity');
                const accepted = this.#accepted(job, receipt.taskId, attempt > 0);
                this.#hooks.receipts.forget(requestId);
                return accepted;
            } catch (error) {
                const runtimeError = ensureError(error);
                if (signal.aborted || !this.#host.isCurrent()) return null;
                if (isStudioMutationUncertain(runtimeError)) {
                    ambiguous = true;
                    local.phase = 'checking';
                    this.#hooks.patch(job);
                    if (!isTransientStudioFailure(runtimeError) || attempt + 1 === ADMISSION_ATTEMPTS) break;
                    await waitForTimerDelay(this.#host.documentRef.defaultView, studioRetryDelayMs(runtimeError, attempt), signal);
                    continue;
                }
                const detail = runtimeError instanceof APIError ? readApiErrorDetail(runtimeError, 'reason') : null;
                const reason = typeof detail === 'string' ? detail : null;
                if (reason === STALE_RUNTIME_REASON && !refreshed && attempt + 1 < ADMISSION_ATTEMPTS) {
                    refreshed = true;
                    const current = await this.#hooks.refreshCatalog();
                    if (current !== null && current !== runtimeId) {
                        runtimeId = current;
                        continue;
                    }
                }
                recoverMutationIdentityTimeSkew(runtimeError);
                if (ambiguous) return this.#unconfirmed(job);
                this.#hooks.receipts.forget(requestId);
                if (reason === UPSCALER_UNAVAILABLE_REASON) this.#host.run('StudioUpscalerCatalogRefresh', async () => void (await this.#hooks.refreshCatalog()));
                return this.#reject(job, runtimeError instanceof APIError ? studioFailureFromApiError(runtimeError) : { code: 'network', message: i18n.t('studio.errors.network') });
            }
        }
        return this.#unconfirmed(job);
    }

    #unconfirmed(job: StudioJob): null {
        return this.#reject(job, { code: 'unknown', message: i18n.t('studio.errors.unconfirmed') });
    }

    #reject(job: StudioJob, error: StudioFailure): null {
        if (job.local !== null) {
            job.local.phase = null;
            job.local.error = error;
            job.local.settledAt = monotonicEpochMs();
        }
        this.#hooks.patch(job);
        return null;
    }

    #accepted(job: StudioJob, taskId: string, recovered: boolean): StudioJob {
        const advanceSeed = this.#seedAdvances.get(job);
        this.#seedAdvances.delete(job);
        advanceSeed?.();
        const jobs = this.#hooks.jobs;
        const existing = jobs.byTask(taskId);
        if (existing !== null && existing !== job) {
            if (job.local !== null) {
                existing.local = { ...job.local, phase: null, error: null, settledAt: isTaskTerminal(existing.task) ? monotonicEpochMs() : null };
            }
            this.#host.state.jobs.delete(job.key);
            this.#hooks.remove(job);
            this.#hooks.show(existing);
            this.#hooks.patch(existing);
            return existing;
        }
        if (job.local !== null) {
            job.local.phase = 'checking';
            job.local.error = null;
            job.local.settledAt = null;
        }
        job.taskId = taskId;
        jobs.rekey(job, taskId);
        this.#host.announce(recovered ? i18n.t('studio.announce.confirmed') : i18n.t('studio.announce.submitted'));
        this.#hooks.patch(job);
        jobs.refresh(taskId);
        return job;
    }
}

export { SubmissionController };
