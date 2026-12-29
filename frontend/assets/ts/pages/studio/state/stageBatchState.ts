/* SoAI - Studio Results batches grouping bursts of jobs into shared rows [frontend/assets/ts/pages/studio/state/stageBatchState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createMutationRequestId } from '@core/mutations/mutationIdentity.ts';
import type { StudioJob, StudioSessionState, StudioStageBatch } from '@pages/studio/contracts/sessionDomain.ts';
import { jobCount, OUTPUT_PAGE_SIZE, sourceTaskId } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { definitiveSubmissionFailure, isJobActive } from '@pages/studio/mappers/jobStatusDomain.ts';
import { isStudioResultId } from '@pages/studio/state/resultsSession.ts';

const MAX_BATCH_IMAGES = 8;

const createStageBatch = (jobs: string[]): StudioStageBatch => ({ key: `studio-batch-${createMutationRequestId()}`, jobs });

const stageJobKeys = (stage: readonly StudioStageBatch[]): string[] => stage.flatMap((batch) => [...batch.jobs].reverse());

const stageBatchOf = (stage: readonly StudioStageBatch[], jobKey: string): StudioStageBatch | null => stage.find((batch) => batch.jobs.includes(jobKey)) ?? null;

const stageBatchJobs = (state: StudioSessionState, batch: StudioStageBatch): StudioJob[] =>
    batch.jobs.flatMap((key) => {
        const job = state.jobs.get(key);
        return job === undefined ? [] : [job];
    });

const jobImageSlots = (job: StudioJob): number => (definitiveSubmissionFailure(job) === null ? Math.max(1, Math.min(jobCount(job), OUTPUT_PAGE_SIZE)) : 1);

const fitsStageBatch = (jobs: readonly StudioJob[], job: StudioJob): boolean => jobs.reduce((total, member) => total + jobImageSlots(member), 0) + jobImageSlots(job) <= MAX_BATCH_IMAGES;

const acceptsStageJob = (state: StudioSessionState, batch: StudioStageBatch, job: StudioJob): boolean => {
    const jobs = stageBatchJobs(state, batch);
    return jobs.some(isJobActive) && fitsStageBatch(jobs, job);
};

const followUpSlot = (state: StudioSessionState, batch: StudioStageBatch, parent: StudioJob, job: StudioJob): number | null => {
    if (!batch.jobs.includes(parent.key) || !fitsStageBatch(stageBatchJobs(state, batch), job)) return null;
    const family = (key: string): boolean => key === parent.key || (parent.taskId !== null && sourceTaskId(state.jobs.get(key)?.detail ?? null) === parent.taskId);
    return batch.jobs.findLastIndex(family) + 1;
};

const stageFromRecord = (tasks: readonly string[], sizes: readonly number[]): StudioStageBatch[] => {
    let offset = 0;
    return sizes.map((size) => {
        const jobs = tasks.slice(offset, offset + size).reverse();
        offset += size;
        return createStageBatch(jobs);
    });
};

const stageToRecord = (stage: readonly StudioStageBatch[], limit: number): { tasks: string[]; batches: number[] } => {
    const tasks: string[] = [];
    const batches: number[] = [];
    for (const batch of stage) {
        const ids = [...batch.jobs].reverse().filter(isStudioResultId);
        if (ids.length === 0) continue;
        if (tasks.length + ids.length > limit) break;
        tasks.push(...ids);
        batches.push(ids.length);
    }
    return { tasks, batches };
};

export { acceptsStageJob, createStageBatch, followUpSlot, MAX_BATCH_IMAGES, stageBatchJobs, stageBatchOf, stageFromRecord, stageJobKeys, stageToRecord };
