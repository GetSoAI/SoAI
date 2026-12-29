/* SoAI - Studio transient inference sample ordering [frontend/assets/ts/pages/studio/state/inferenceProgressState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioTaskDetail, StudioTaskSummary } from '@core/api/contracts/studioContracts.ts';
import type { StudioInferenceProgress } from '@core/api/contracts/studioInferenceProgress.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { isTaskTerminal } from '@pages/studio/mappers/jobStatusDomain.ts';
import { isCancellationPending } from '@pages/studio/state/jobCancellationDomain.ts';

const mergeStudioInferenceProgress = (job: StudioJob, task: StudioTaskSummary | null, incoming: StudioInferenceProgress | undefined): boolean => {
    if (task === null || task.imageUnavailable || isTaskTerminal(task) || task.cancellationRequestedAtMs !== null || isCancellationPending(job)) {
        const changed = job.inferenceProgress !== undefined;
        delete job.inferenceProgress;
        return changed;
    }
    if (incoming === undefined || incoming.revision <= (job.inferenceProgress?.revision ?? -1)) return false;
    const total = task.outputProgress?.total ?? task.outputCount;
    if (incoming.outputIndex >= total || incoming.outputIndex < (task.outputProgress?.settled ?? 0)) return false;
    job.inferenceProgress = incoming;
    return true;
};

const measuredOutputFraction = (job: StudioJob, settled: number): number => {
    const progress = job.inferenceProgress;
    if (progress === undefined || progress.outputIndex !== settled || progress.completedSteps === null || isCancellationPending(job) || job.task?.cancellationRequestedAtMs !== null) return 0;
    return Math.min(0.99, progress.completedSteps / progress.totalSteps);
};

const weightedProgressPercent = (settled: number, inferred: number, total: number): number => (settled < total ? Math.min(99, ((settled + inferred) / total) * 100) : 100);

class StudioInferenceProgressState {
    readonly #host: StudioPageHost;
    readonly #changed: ((job: StudioJob) => void) | undefined;
    #session = 0;
    #connected = true;

    constructor(host: StudioPageHost, changed: ((job: StudioJob) => void) | undefined) {
        this.#host = host;
        this.#changed = changed;
    }

    get session(): number {
        return this.#session;
    }

    needsSnapshot(session: number): boolean {
        return this.#connected && session !== this.#session;
    }

    snapshot(job: StudioJob | null, detail: StudioTaskDetail, session: number | undefined): void {
        if (session === this.#session && detail.inferenceProgress !== undefined) this.receive(job, detail.inferenceProgress);
    }

    receive(job: StudioJob | null, progress: StudioInferenceProgress): void {
        if (this.#connected && this.#host.isCurrent() && job !== null && mergeStudioInferenceProgress(job, job.task, progress)) this.#changed?.(job);
    }

    disconnect(): void {
        if (!this.#connected) return;
        this.#connected = false;
        this.#session += 1;
        for (const job of this.#host.state.jobs.values()) {
            if (job.inferenceProgress === undefined) continue;
            delete job.inferenceProgress;
            this.#changed?.(job);
        }
    }

    connect(): void {
        if (this.#connected) return;
        this.#connected = true;
        this.#session += 1;
    }
}

export { measuredOutputFraction, mergeStudioInferenceProgress, StudioInferenceProgressState, weightedProgressPercent };
