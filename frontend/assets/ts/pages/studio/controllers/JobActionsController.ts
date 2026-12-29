/* SoAI - Studio job card actions [frontend/assets/ts/pages/studio/controllers/JobActionsController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readStudioOutputIndex, type StudioTaskSummary } from '@core/api/contracts/studioContracts.ts';
import { APIError } from '@core/apiError.ts';
import { dom } from '@core/dom/dom.ts';
import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { downloadStudioArtifact } from '@pages/studio/modals/imagePreviewDomain.ts';
import { runWithLoadingButton } from '@core/ui/loadingbuttons/service.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob, StudioStageBatch } from '@pages/studio/contracts/sessionDomain.ts';
import type { JobsController } from '@pages/studio/controllers/JobsController.ts';
import type { StageController } from '@pages/studio/controllers/StageController.ts';
import type { SubmissionController } from '@pages/studio/controllers/SubmissionController.ts';
import { hasGroupedResultSlot, isRejectedSubmission, type StudioBatchSlot } from '@pages/studio/mappers/batchDomain.ts';
import { areFilesAccessible, isCancellable, isDeletionActive, isVisibleResultImage, jobCount, jobOutputs, OUTPUT_PAGE_SIZE, outputAt, tileState } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { definitiveSubmissionFailure, isTaskTerminal, presentJobStatus, retryableOutputCount } from '@pages/studio/mappers/jobStatusDomain.ts';
import { replayRequest, retryImageRequests } from '@pages/studio/mappers/requestReplayDomain.ts';
import { optionalStudioChild } from '@pages/studio/dom.ts';
import type { StudioOutputMedia } from '@pages/studio/services/outputMediaManager.ts';
import { beginJobCancellation, endJobCancellation } from '@pages/studio/state/jobCancellationDomain.ts';
import { removedResultImages, standaloneResults } from '@pages/studio/state/resultImagePlacementDomain.ts';
import { stageBatchJobs } from '@pages/studio/state/stageBatchState.ts';

interface JobActionsHooks {
    readonly jobs: JobsController;
    readonly stage: StageController;
    readonly submission: SubmissionController;
    readonly media: StudioOutputMedia;
    patch(job: StudioJob): void;
}

class JobActionsController {
    readonly #host: StudioPageHost;
    readonly #hooks: JobActionsHooks;
    readonly #retrying = new WeakSet<StudioJob>();

    constructor(host: StudioPageHost, hooks: JobActionsHooks) {
        this.#host = host;
        this.#hooks = hooks;
    }

    jobOf(element: HTMLElement): StudioJob | null {
        const key = element.closest('[data-job]');
        return key instanceof HTMLElement ? this.#hooks.jobs.byKey(key.dataset['job'] ?? '') : null;
    }

    placeImage(element: HTMLElement, job: StudioJob, batch: StudioStageBatch, detach: boolean): void {
        const index = this.outputIndexOf(element);
        if (index !== null && this.#host.isCurrent() && (!detach || this.#host.state.access.readFiles)) this.#hooks.stage.placeImage(job, index, detach, batch);
    }

    outputIndexOf(element: HTMLElement): number | null {
        const slot = element.closest<HTMLElement>('.studio-output[data-output]');
        const value = slot?.dataset['output'];
        return value !== undefined && /^\d+$/u.test(value) && Number(value) < Number.MAX_SAFE_INTEGER ? readStudioOutputIndex(Number(value)) : null;
    }

    cancelOutputTask(element: HTMLElement, job: StudioJob, batch: StudioStageBatch): void {
        const index = this.outputIndexOf(element);
        if (index === null || !hasGroupedResultSlot(this.#host.state, batch, job, index)) return;
        const tile = tileState(job, index, this.#host.state);
        if (tile.kind === 'pending' && tile.knownPending) this.cancel(job);
    }

    deleteRejectedJob(element: HTMLElement, job: StudioJob, batch: StudioStageBatch): void {
        const { state, ui, documentRef } = this.#host;
        if (!this.#host.isCurrent() || state.jobs.get(job.key) !== job || definitiveSubmissionFailure(job) === null || !hasGroupedResultSlot(state, batch, job, 0)) return;
        const restoreFocus = documentRef.activeElement === element;
        const row = element.closest<HTMLElement>('.studio-job-row');
        state.jobs.delete(job.key);
        this.#hooks.stage.removeJob(job);
        this.#hooks.jobs.prune();
        if (!restoreFocus) return;
        const controls = row === null ? [] : dom.resolveAll(`[data-action="${STUDIO_ACTIONS.deleteRejectedJob}"], .studio-output-open, .studio-job-close, .studio-job-more`, row);
        const target = controls.find((control): control is HTMLElement => control instanceof HTMLElement && isAvailableFocusTarget(control));
        (target ?? optionalStudioChild(ui.section, '#studio-view-results', HTMLElement))?.focus({ preventScroll: true });
    }

    cancel(job: StudioJob): void {
        const task = job.task;
        if (!this.#host.canMutate() || task === null || !isCancellable(job)) return;
        if (!this.#host.state.access.rename) {
            this.#host.feedback.warning(i18n.t('studio.blocking.notAllowed'));
            return;
        }
        beginJobCancellation(job);
        this.#hooks.patch(job);
        this.#host.run('StudioCancel', async () => {
            let accepted = false;
            try {
                await this.#host.api.studio.cancel(task.taskId);
                accepted = true;
            } catch (error) {
                if (!this.#host.isCurrent()) return;
                if (error instanceof APIError && error.code === 'invalid_state') {
                    const read = await this.#hooks.jobs.readDetail(task.taskId, job);
                    if (read !== null) this.#hooks.jobs.applyRead(job, read);
                    if (isTaskTerminal(job.task)) return;
                }
                throw ensureError(error);
            } finally {
                if (!accepted) endJobCancellation(job);
                if (this.#host.isCurrent()) {
                    this.#hooks.patch(job);
                    this.#hooks.jobs.refresh(task.taskId);
                }
            }
        });
    }

    batchOf(element: HTMLElement): StudioStageBatch | null {
        const row = element.closest('[data-batch]');
        return row instanceof HTMLElement ? ([...this.#host.state.stage, ...standaloneResults(this.#host.state)].find((batch) => batch.key === row.dataset['batch']) ?? null) : null;
    }

    cancelBatch(batch: StudioStageBatch): void {
        for (const job of stageBatchJobs(this.#host.state, batch)) this.cancel(job);
    }

    close(batch: StudioStageBatch, restoreFocus: boolean): void {
        const row = optionalStudioChild(this.#host.ui.stage, `:scope > [data-batch="${CSS.escape(batch.key)}"]`, HTMLElement);
        const next = row?.nextElementSibling ?? row?.previousElementSibling ?? null;
        for (const job of stageBatchJobs(this.#host.state, batch)) if (isRejectedSubmission(job)) this.#host.state.jobs.delete(job.key);
        this.#hooks.stage.removeBatch(batch);
        this.#hooks.jobs.prune();
        if (!restoreFocus) return;
        const target = next instanceof HTMLElement ? optionalStudioChild(next, '.studio-job-close', HTMLElement) : null;
        const generate = optionalStudioChild(this.#host.ui.bar, '[data-studio-ref="generate"]:not([aria-disabled="true"])', HTMLElement);
        const candidates = [target, generate, optionalStudioChild(this.#host.ui.section, '#studio-view-results', HTMLElement)];
        candidates.find((control) => control !== null && isAvailableFocusTarget(control))?.focus({ preventScroll: true });
    }

    verify(job: StudioJob, control: HTMLElement): void {
        const taskId = job.taskId;
        if (taskId === null) return;
        this.#host.run('StudioVerify', () =>
            runWithLoadingButton(control, async () => {
                const read = await this.#hooks.jobs.readDetail(taskId, job, true);
                if (read === null || !this.#hooks.jobs.applyRead(job, read)) return;
                this.#hooks.media.forget(taskId);
                this.#host.announce(i18n.t('studio.announce.checked'));
            })
        );
    }

    page(job: StudioJob, next: boolean, control: HTMLElement): void {
        this.#host.run('StudioOutputPage', () =>
            runWithLoadingButton(control, async () => {
                await this.#hooks.jobs.pageOutputs(job, next);
            })
        );
    }

    retry(job: StudioJob): void {
        this.#host.run('StudioRetry', async (signal) => {
            if (this.#retrying.has(job) || isDeletionActive(job)) return;
            this.#retrying.add(job);
            try {
                await this.#retry(job, signal);
            } finally {
                this.#retrying.delete(job);
            }
        });
    }

    async #retry(job: StudioJob, signal: AbortSignal): Promise<void> {
        const detail = await this.#hooks.jobs.load(job);
        const task = job.task;
        if (task === null || task.imageUnavailable) return;
        const status = presentJobStatus(job);
        const partial = status.key === 'partial';
        if (!partial && status.key !== 'failed' && status.key !== 'interrupted') return;
        const count = partial ? retryableOutputCount(task) : jobCount(job);
        if (count <= 0) return;
        const base = job.local?.request ?? (detail?.requested ? replayRequest(detail.requested, null) : null);
        if (base === null) {
            this.#host.feedback.warning(i18n.t('studio.job.retryUnavailable'));
            return;
        }
        const missingOutputs = partial ? await this.#missingOutputs(task, signal) : null;
        if (!this.#host.isCurrent() || signal.aborted) return;
        if (missingOutputs !== null && missingOutputs.indices.length !== count) throw new TypeError('Studio retry outputs do not match the recorded progress.');
        const replay = base.deliveryFormat === undefined && detail?.effectiveDeliveryFormat !== undefined ? { ...base, deliveryFormat: detail.effectiveDeliveryFormat } : base;
        const requests = retryImageRequests(replay, count, missingOutputs?.indices ?? null);
        const mayExist = task.outputs.some((output) => output.type === 'unproduced' && output.attempt === 'unconfirmed') || task.errorType === 'interrupted' || missingOutputs?.mayExist === true;
        const confirmed = await this.#host.confirm({
            title: partial ? i18n.plural('studio.retry.missingTitle', count, { count: i18n.formatNumber(count) }) : i18n.t('studio.retry.title'),
            message: `${mayExist ? `${i18n.t('studio.retry.mayExist')} ` : ''}${partial ? i18n.t('studio.retry.messageMissing') : i18n.t('studio.retry.message')}`,
            confirmText: mayExist ? i18n.t('studio.retry.anyway') : partial ? i18n.t('studio.retry.confirmMissing') : i18n.t('studio.retry.confirm'),
            variant: mayExist ? 'warning' : 'info'
        });
        if (!confirmed) return;
        const local = job.local ?? null;
        for (const request of requests) {
            if (!this.#host.isCurrent() || signal.aborted || this.#hooks.jobs.byTask(task.taskId) !== job || job.task?.updatedAtMs !== task.updatedAtMs || isDeletionActive(job)) return;
            await this.#hooks.submission.submit({
                prompt: request.operation === 'image_upscale' ? null : request.prompt,
                usedPrompt: null,
                translatedWith: null,
                count: request.operation === 'image_upscale' ? 1 : (request.totalCount ?? count),
                width: local?.width ?? null,
                height: local?.height ?? null,
                source: local?.source ?? null,
                factor: local?.factor ?? null,
                masked: local?.masked ?? false,
                request,
                draft: local?.draft ?? null,
                mode: local?.mode ?? (request.operation === 'image_edit' ? 'edit' : request.operation === 'image_upscale' ? 'upscale' : 'create')
            });
        }
    }

    async #missingOutputs(task: Extract<StudioTaskSummary, { imageUnavailable: false }>, signal: AbortSignal): Promise<{ indices: number[]; mayExist: boolean }> {
        const progress = task.outputProgress;
        if (progress === null) return { indices: task.outputs.filter((output) => output.type === 'failed' || output.type === 'unproduced').map((output) => output.index), mayExist: false };
        const saved = new Set<number>();
        const blocked = new Set<number>();
        let mayExist = false;
        let afterIndex: number | null = null;
        do {
            throwIfAborted(signal);
            const page = await this.#host.api.studio.outputs(task.taskId, { ...(afterIndex === null ? {} : { afterIndex }), limit: OUTPUT_PAGE_SIZE }, { signal });
            if (page.outputProgress?.total !== progress.total || page.outputProgress.saved !== progress.saved || page.outputProgress.blocked !== progress.blocked || page.outputs.some((output) => output.index <= (afterIndex ?? -1))) throw new TypeError('Studio retry output progress changed while reading the job.');
            for (const output of page.outputs) {
                if (output.type === 'blocked') blocked.add(output.index);
                if (output.type === 'produced') {
                    if (output.publication === 'saved') saved.add(output.index);
                    else mayExist = true;
                }
            }
            afterIndex = page.nextAfterIndex;
        } while (afterIndex !== null);
        if (saved.size !== progress.saved || blocked.size !== progress.blocked) throw new TypeError('Studio retry output listings do not match the recorded progress.');
        return { indices: Array.from({ length: progress.total }, (_value, index) => index).filter((index) => !saved.has(index) && !blocked.has(index)), mayExist };
    }

    async #download(job: StudioJob, index: number): Promise<boolean> {
        const taskId = job.taskId;
        const output = outputAt(job, index);
        if (taskId === null || output?.type !== 'produced') return false;
        return await downloadStudioArtifact(this.#host, { taskId, index });
    }

    download(job: StudioJob, index: number): void {
        this.#host.run('StudioDownload', async () => {
            const downloaded = await this.#download(job, index);
            if (downloaded === false && this.#host.isCurrent()) this.#host.feedback.warning(i18n.t('studio.tile.downloadFailed'));
        });
    }

    downloadAll(jobs: readonly StudioJob[], slots?: readonly StudioBatchSlot[]): void {
        const outputs = (slots ?? jobs.flatMap((job) => jobOutputs(job).map((output) => ({ job, index: output.index })))).filter(({ job, index }) => {
            const output = outputAt(job, index);
            return areFilesAccessible(job) && output?.type === 'produced' && output.availability !== 'missing' && output.availability !== 'replaced';
        });
        this.#host.run('StudioDownloadPage', async () => {
            let failed = false;
            for (const { job, index } of outputs) {
                if (!this.#host.isCurrent()) return;
                if (!this.#host.state.access.readFiles) return;
                if (slots !== undefined && (removedResultImages(this.#host.state, job.key).has(index) || !isVisibleResultImage(this.#host.state, job, index))) continue;
                const downloaded = await this.#download(job, index);
                if (!downloaded) failed = true;
            }
            if (failed && this.#host.isCurrent()) this.#host.feedback.warning(i18n.t('studio.tile.downloadFailed'));
        });
    }
}

export { JobActionsController };
