/* SoAI - Studio job registry, task reads and realtime updates [frontend/assets/ts/pages/studio/controllers/JobsController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { monotonicEpochMs } from '@core/time/clock.ts';
import type { StudioTaskDetail, StudioTaskSummary } from '@core/api/contracts/studioContracts.ts';
import { APIError } from '@core/apiError.ts';
import { waitForTimerDelay } from '@core/concurrency/timerDelay.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import type { OperationEvent } from '@core/realtime/streammanager/types.ts';
import { mergeStudioInferenceProgress, StudioInferenceProgressState } from '@pages/studio/state/inferenceProgressState.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob, StudioOutputPageState } from '@pages/studio/contracts/sessionDomain.ts';
import { jobOutputs, OUTPUT_PAGE_SIZE, sourceTaskId } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { isJobActive, isTaskTerminal } from '@pages/studio/mappers/jobStatusDomain.ts';
import { isTransientStudioFailure, STUDIO_RECOVERY_ATTEMPTS, studioRetryDelayMs } from '@pages/studio/services/recoveryPolicyDomain.ts';
import { isStudioResultId } from '@pages/studio/state/resultsSession.ts';
import { endJobCancellation } from '@pages/studio/state/jobCancellationDomain.ts';
import { retainResultOutput, retainedResultIndices } from '@pages/studio/state/resultOutputRecordsDomain.ts';
import { standaloneResults } from '@pages/studio/state/resultImagePlacementDomain.ts';
import { stageJobKeys } from '@pages/studio/state/stageBatchState.ts';

interface JobsHooks {
    patch(job: StudioJob): void;
    progress?(job: StudioJob): void;
    discovered(job: StudioJob, parent: StudioJob | null): void;
    terminal(job: StudioJob): void;
    rekeyed(previous: string, next: string): void;
    missing(job: StudioJob, focusOrigin?: Element | null): void;
    missingStaged?(taskId: string): void;
}

interface StudioTaskRead {
    readonly detail: StudioTaskDetail;
    readonly page: StudioOutputPageState;
    readonly selection?: number;
    readonly progressSession?: number;
}

class StudioTaskAbsent extends Error {}

const NOT_FOUND_STATUSES: ReadonlySet<number> = new Set([404, 410]);

const createJob = (key: string, patch: Partial<StudioJob> = {}): StudioJob => ({ key, taskId: null, task: null, detail: null, local: null, outputAfter: -1, nextOutput: null, pagedOutputs: null, recoveryFailed: false, ...patch });

const readTaskId = (event: OperationEvent): string | null => {
    const candidates = [event.id, event.meta['taskId'], event.meta['task_id'], event.data['task_id']];
    for (const candidate of candidates) if (isStudioResultId(candidate)) return candidate;
    return null;
};

export const outputAfterFor = (index: number): number => Math.floor(index / OUTPUT_PAGE_SIZE) * OUTPUT_PAGE_SIZE - 1;

class JobsController {
    readonly inferenceProgress: StudioInferenceProgressState;
    readonly #host: StudioPageHost;
    readonly #hooks: JobsHooks;
    readonly #refreshing = new Map<string, { again: boolean }>();
    readonly #pendingReceipts = new Map<string, Promise<void>>();
    readonly #pageRequests = new WeakMap<StudioJob, number>();
    readonly #removed = new Set<string>();

    constructor(host: StudioPageHost, hooks: JobsHooks) {
        this.#host = host;
        this.#hooks = hooks;
        this.inferenceProgress = new StudioInferenceProgressState(host, hooks.progress);
    }

    byKey(key: string): StudioJob | null {
        return this.#host.state.jobs.get(key) ?? null;
    }

    byTask(taskId: string): StudioJob | null {
        const job = this.#host.state.jobs.get(taskId);
        return job?.taskId === taskId ? job : null;
    }

    add(job: StudioJob): void {
        this.#host.state.jobs.set(job.key, job);
    }

    ensureForTask(task: StudioTaskSummary | StudioTaskDetail): StudioJob | null {
        if (!this.#host.isCurrent() || this.#removed.has(task.taskId)) return null;
        const existing = this.byTask(task.taskId);
        if (existing !== null) return existing;
        const job = createJob(task.taskId, { taskId: task.taskId, task, detail: 'requested' in task ? task : null });
        this.add(job);
        return job;
    }

    rekey(job: StudioJob, key: string): void {
        const previous = job.key;
        if (previous === key) return;
        this.#host.state.jobs.delete(previous);
        job.key = key;
        this.#host.state.jobs.set(key, job);
        this.#hooks.rekeyed(previous, key);
    }

    removeTask(taskId: string, focusOrigin: Element | null = null): void {
        this.#removed.add(taskId);
        const existing = this.byTask(taskId);
        if (existing !== null) this.#hooks.missing(existing, focusOrigin);
        else this.#hooks.missingStaged?.(taskId);
    }

    trackReceipt(taskId: string, receipt: Promise<void>): void {
        this.#pendingReceipts.set(taskId, receipt);
        void receipt
            .finally(() => {
                if (this.#pendingReceipts.get(taskId) === receipt) this.#pendingReceipts.delete(taskId);
            })
            .catch((error) => this.#host.feedback.handle(ensureError(error), 'StudioReceiptTracking'));
    }

    async readDetail(taskId: string, job: StudioJob | null, verify = false): Promise<StudioTaskRead | null> {
        const { api } = this.#host;
        const progressSession = this.inferenceProgress.session;
        const outputAfter = job?.outputAfter ?? -1;
        const selection = job === null ? 0 : (this.#pageRequests.get(job) ?? 0);
        const signal = this.#host.signal();
        const detail = await (verify && !(job?.task?.imageUnavailable === false && job.task.outputProgress !== null) ? api.studio.refresh(taskId, { signal }) : api.studio.get(taskId, { signal })).catch((error) => {
            const runtimeError = ensureError(error);
            throw runtimeError instanceof APIError && NOT_FOUND_STATUSES.has(runtimeError.status) ? new StudioTaskAbsent(taskId, { cause: runtimeError }) : runtimeError;
        });
        if (detail.taskId !== taskId) throw new TypeError('Studio returned a different job identity');
        return { ...(await this.readOutputPage(detail, outputAfter, verify)), selection, progressSession };
    }

    async readOutputPage(detail: StudioTaskDetail, outputAfter: number, verify = false, signal = this.#host.signal()): Promise<StudioTaskRead> {
        if (detail.imageUnavailable || detail.outputProgress === null) return { detail, page: { outputAfter: -1, pagedOutputs: null, nextOutput: null } };
        const page = await this.#host.api.studio.outputs(detail.taskId, { ...(outputAfter >= 0 ? { afterIndex: outputAfter } : {}), limit: OUTPUT_PAGE_SIZE, verify }, { signal });
        if (page.outputs.some((output) => output.index <= outputAfter || output.index > outputAfter + OUTPUT_PAGE_SIZE)) throw new TypeError('Studio returned outputs outside the requested page');
        return { detail: { ...detail, outputProgress: page.outputProgress ?? detail.outputProgress }, page: { outputAfter, pagedOutputs: page.outputs, nextOutput: page.nextAfterIndex } };
    }

    apply(job: StudioJob, task: StudioTaskSummary | StudioTaskDetail, page?: StudioOutputPageState, selectPage = false): boolean {
        if (!this.#host.isCurrent() || this.#removed.has(task.taskId) || this.byTask(task.taskId) !== job) return false;
        const current = job.task;
        const wasTerminal = isTaskTerminal(current);
        const fresh = current === null || (task.updatedAtMs >= current.updatedAtMs && (!wasTerminal || isTaskTerminal(task)));
        const currentSettled = current !== null && !current.imageUnavailable ? (current.outputProgress?.settled ?? null) : null;
        const nextSettled = !task.imageUnavailable ? (task.outputProgress?.settled ?? null) : null;
        const progressAdvanced = nextSettled !== null && (currentSettled === null || nextSettled > currentSettled);
        const progressRegressed = currentSettled !== null && nextSettled !== null && nextSettled < currentSettled;
        const titleAdvanced = current !== null && task.titleRevision > current.titleRevision;
        const updatePage = page !== undefined && fresh && !progressRegressed && (selectPage || page.outputAfter === job.outputAfter);
        if (selectPage && !updatePage) return false;
        const incomingDetail = 'requested' in task ? task : null;
        const detail = (fresh || job.detail === null ? incomingDetail : null) ?? job.detail;
        const priorDeletion = current?.deletion ?? null;
        const deletion = task.deletion !== null && (priorDeletion === null || task.deletion.updatedAtMs > priorDeletion.updatedAtMs) ? task.deletion : priorDeletion;
        if (!fresh && !progressAdvanced && !titleAdvanced && !updatePage && detail === job.detail && deletion === priorDeletion) return false;
        let merged = fresh ? task : current;
        if (!merged.imageUnavailable && progressRegressed && current !== null && !current.imageUnavailable) merged = { ...merged, outputProgress: current.outputProgress };
        if (!fresh && !merged.imageUnavailable && progressAdvanced && !task.imageUnavailable) merged = { ...merged, outputProgress: task.outputProgress };
        if (fresh && incomingDetail === null && !merged.imageUnavailable && detail !== null && !detail.imageUnavailable) {
            merged = {
                ...merged,
                outputs: merged.outputs.map((output) => {
                    const prior = detail.outputs.find((candidate) => candidate.index === output.index);
                    return output.type === 'produced' && prior?.type === 'produced' ? { ...output, workspacePath: prior.workspacePath, sha256: prior.sha256 } : output;
                })
            };
        }
        const title = titleAdvanced || current === null || (fresh && task.titleRevision === current.titleRevision) ? task : current;
        merged = { ...merged, title: title.title, titleRevision: title.titleRevision, deletion };
        if (updatePage) {
            for (const index of retainedResultIndices(job)) if (index > page.outputAfter && index <= page.outputAfter + OUTPUT_PAGE_SIZE) retainResultOutput(job, index, page.pagedOutputs?.find((output) => output.index === index) ?? null);
            job.outputAfter = page.outputAfter;
            job.pagedOutputs = page.pagedOutputs;
            job.nextOutput = page.nextOutput;
        }
        if (!isTaskTerminal(merged) && merged.cancellationRequestedAtMs === null && current?.cancellationRequestedAtMs != null) merged = { ...merged, cancellationRequestedAtMs: current.cancellationRequestedAtMs };
        if (isTaskTerminal(merged) || merged.cancellationRequestedAtMs !== null) endJobCancellation(job);
        job.task = merged;
        mergeStudioInferenceProgress(job, merged, undefined);
        if (detail !== null) job.detail = { ...detail, ...merged };
        if (fresh && incomingDetail !== null) job.recoveryFailed = false;
        if (fresh && job.local !== null) {
            job.local.phase = null;
            if (!wasTerminal) job.local.settledAt = isTaskTerminal(merged) ? monotonicEpochMs() : null;
        }
        this.#hooks.patch(job);
        if (!wasTerminal && isTaskTerminal(merged)) this.#hooks.terminal(job);
        return true;
    }

    applyRead(job: StudioJob, read: StudioTaskRead): boolean {
        const page = read.selection === undefined || read.selection === (this.#pageRequests.get(job) ?? 0) ? read.page : undefined;
        const applied = this.apply(job, read.detail, page);
        if (!this.#removed.has(read.detail.taskId) && this.byTask(read.detail.taskId) === job) this.inferenceProgress.snapshot(job, read.detail, read.progressSession);
        return applied;
    }

    async load(job: StudioJob, force = false): Promise<StudioTaskDetail | null> {
        const taskId = job.taskId;
        if (taskId === null) return null;
        if (job.detail !== null && !force) return job.detail;
        try {
            const read = await this.readDetail(taskId, job);
            if (read !== null) this.applyRead(job, read);
        } catch (error) {
            const runtimeError = ensureError(error);
            if (runtimeError instanceof StudioTaskAbsent) {
                if (this.#host.isCurrent() && this.byTask(taskId) === job) this.removeTask(taskId);
                return null;
            }
            throw runtimeError;
        }
        return job.detail;
    }

    refresh(taskId: string): void {
        if (!this.#host.isCurrent() || this.#removed.has(taskId)) return;
        const running = this.#refreshing.get(taskId);
        if (running !== undefined) {
            running.again = true;
            return;
        }
        const entry = { again: false };
        this.#refreshing.set(taskId, entry);
        this.#host.run('StudioTaskRefresh', async (signal) => {
            try {
                do {
                    entry.again = false;
                    await this.#refreshOnce(taskId, signal);
                } while (entry.again && this.#host.isCurrent());
            } finally {
                this.#refreshing.delete(taskId);
            }
        });
    }

    async #refreshOnce(taskId: string, signal: AbortSignal): Promise<void> {
        for (let attempt = 0; ; attempt += 1) {
            try {
                if (this.byTask(taskId) === null) await this.#pendingReceipts.get(taskId);
                if (signal.aborted || this.#removed.has(taskId)) return;
                await this.#reconcile(taskId);
                return;
            } catch (error) {
                const runtimeError = ensureError(error);
                const job = this.byTask(taskId);
                if (isAbortError(runtimeError) || !this.#host.isCurrent()) return;
                if (runtimeError instanceof StudioTaskAbsent) {
                    if (job !== null) this.removeTask(taskId);
                    return;
                }
                if (isTransientStudioFailure(runtimeError) && attempt + 1 < STUDIO_RECOVERY_ATTEMPTS) {
                    await waitForTimerDelay(this.#host.documentRef.defaultView, studioRetryDelayMs(runtimeError, attempt), signal);
                    continue;
                }
                this.#recoveryFailed(job, runtimeError);
                return;
            }
        }
    }

    async #reconcile(taskId: string): Promise<void> {
        let job = this.byTask(taskId);
        const read = await this.readDetail(taskId, job);
        if (read === null || !this.#host.isCurrent()) return;
        if (job === null) {
            job = this.byTask(taskId) ?? this.ensureForTask(read.detail);
            if (job === null) return;
            const parentId = sourceTaskId(read.detail);
            const parent = parentId === null ? null : this.byTask(parentId);
            this.#hooks.discovered(job, parent);
            if (parentId !== null && parent !== null) this.refresh(parentId);
        }
        this.applyRead(job, read);
    }

    #recoveryFailed(job: StudioJob | null, error: Error): void {
        if (job !== null) {
            if (job.task === null && job.local?.phase === 'checking') {
                job.local.phase = null;
                job.local.settledAt = monotonicEpochMs();
            }
            job.recoveryFailed = true;
            this.#hooks.patch(job);
        }
        this.#host.feedback.handle(error, 'StudioTaskRefresh', { severity: 'warn' });
    }

    onOperation(event: OperationEvent): void {
        const taskId = readTaskId(event);
        if (taskId !== null) this.refresh(taskId);
    }

    reconcileKnown(): void {
        const { state } = this.#host;
        const staged = new Set(stageJobKeys(state.stage));
        for (const job of state.jobs.values()) {
            if (job.taskId === null || (staged.has(job.key) && job.detail === null && job.task !== null)) continue;
            if (staged.has(job.key) || isJobActive(job) || job.local?.phase === 'checking') this.refresh(job.taskId);
        }
    }

    prune(): void {
        const { jobs, stage, history } = this.#host.state;
        const retained = new Set([...stageJobKeys(stage), ...standaloneResults(this.#host.state).flatMap((row) => row.jobs), ...history.ids]);
        for (const id of [...retained]) {
            const job = jobs.get(id);
            if (job === undefined) continue;
            for (const output of jobOutputs(job)) {
                if (output.type === 'produced' && output.followUp?.taskId != null) retained.add(output.followUp.taskId);
            }
        }
        for (const [id, job] of jobs) {
            if (!retained.has(id) && (job.task?.deletion == null || job.task.deletion.phase === 'failed') && (job.local === null || job.task !== null) && !isJobActive(job)) jobs.delete(id);
        }
    }

    #beginPageSelection(job: StudioJob): number {
        const selection = (this.#pageRequests.get(job) ?? 0) + 1;
        this.#pageRequests.set(job, selection);
        return selection;
    }

    async loadOutputPage(job: StudioJob, detail: Extract<StudioTaskDetail, { imageUnavailable: false }>, index: number, signal: AbortSignal): Promise<boolean> {
        const selection = this.#beginPageSelection(job);
        const read = await this.readOutputPage(detail, outputAfterFor(index), false, signal);
        return !signal.aborted && this.#pageRequests.get(job) === selection && this.apply(job, read.detail, read.page, true);
    }

    async pageOutputs(job: StudioJob, next: boolean): Promise<boolean> {
        if (job.taskId === null || (next ? job.nextOutput === null : job.outputAfter < 0)) return false;
        const sequence = this.#beginPageSelection(job);
        const outputAfter = next ? (job.nextOutput ?? -1) : Math.max(-1, job.outputAfter - OUTPUT_PAGE_SIZE);
        try {
            const detail = await this.#host.api.studio.get(job.taskId, { signal: this.#host.signal() });
            if (detail.taskId !== job.taskId) throw new TypeError('Studio returned a different job identity');
            const read = await this.readOutputPage(detail, outputAfter);
            return this.#pageRequests.get(job) === sequence && this.apply(job, read.detail, read.page, true);
        } catch (error) {
            const runtimeError = ensureError(error);
            if (isAbortError(runtimeError) || !this.#host.isCurrent() || this.#pageRequests.get(job) !== sequence) return false;
            this.#host.feedback.handle(runtimeError, 'StudioOutputPage', { severity: 'warn' });
            this.#host.feedback.warning(i18n.t('studio.job.pageFailed'));
            return false;
        }
    }
}

export { createJob, JobsController };
export type { StudioTaskRead };
