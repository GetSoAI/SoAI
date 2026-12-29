/* SoAI - Studio Results batch row text and output slots [frontend/assets/ts/pages/studio/mappers/batchDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { getListFormat, getResolvedLocalizationLocale } from '@core/localization/public.ts';
import { formatWholeDurationFromMs } from '@core/primitives/duration.ts';
import type { StudioCatalog } from '@pages/studio/contracts/catalogDomain.ts';
import type { StudioJob, StudioSessionState, StudioStageBatch } from '@pages/studio/contracts/sessionDomain.ts';
import { compactOutputs, isChatJob, isDeletable, isSupersededOriginal, jobCount, jobMeta, jobModelLabel, jobOperation, jobOutputs, jobSavedCount, jobSettledAt, jobStartedAt, jobTime, jobTitle, operationTitle, outputIndices, savedProgressLabel } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { stageBatchJobs } from '@pages/studio/state/stageBatchState.ts';
import { removedResultImages } from '@pages/studio/state/resultImagePlacementDomain.ts';
import { definitiveSubmissionFailure, isJobActive, isTaskTerminal, submissionFailure } from '@pages/studio/mappers/jobStatusDomain.ts';

interface StudioBatchSlot {
    readonly job: StudioJob;
    readonly index: number;
}

const distinct = (values: readonly string[]): string[] => [...new Set(values.filter((value) => value !== ''))];

const joinUnits = (values: readonly string[]): string => getListFormat(getResolvedLocalizationLocale(), { style: 'short', type: 'unit' }).format(values);

const isRejectedSubmission = (job: StudioJob): boolean => submissionFailure(job) !== null;

const awaitsReceipt = (job: StudioJob): boolean => job.taskId === null && !isRejectedSubmission(job);

const batchDeletionTargets = (jobs: readonly StudioJob[]): StudioJob[] => jobs.filter((job) => job.taskId !== null && job.task !== null);

const batchDeletable = (jobs: readonly StudioJob[]): boolean => batchDeletionTargets(jobs).length > 0 && !jobs.some(awaitsReceipt) && batchDeletionTargets(jobs).every(isDeletable);

const resultSlotCount = (state: StudioSessionState, job: StudioJob): number => {
    if (definitiveSubmissionFailure(job) !== null) return 1;
    if (isRejectedSubmission(job)) return 0;
    const removed = removedResultImages(state, job.key);
    const replaced = jobOutputs(job).filter((output) => !removed.has(output.index) && isSupersededOriginal(state, job, output.index)).length;
    return Math.max(0, jobCount(job) - removed.size - replaced);
};

const isGroupedResult = (state: StudioSessionState, jobs: readonly StudioJob[]): boolean => jobs.reduce((count, job) => count + resultSlotCount(state, job), 0) > 1;

const batchRunActive = (jobs: readonly StudioJob[]): boolean => jobs.some((job) => isJobActive(job) && !isRejectedSubmission(job));

const batchSlots = (state: StudioSessionState, jobs: readonly StudioJob[], grouped = isGroupedResult(state, jobs)): StudioBatchSlot[] =>
    jobs.flatMap((job) => {
        if (isRejectedSubmission(job)) return grouped && definitiveSubmissionFailure(job) !== null ? [{ job, index: 0 }] : [];
        const removed = removedResultImages(state, job.key);
        return outputIndices(job).flatMap((index) => (removed.has(index) || isSupersededOriginal(state, job, index) ? [] : [{ job, index }]));
    });

const hasGroupedResultSlot = (state: StudioSessionState, batch: StudioStageBatch, job: StudioJob, index: number): boolean => {
    if (!state.stage.includes(batch)) return false;
    const jobs = stageBatchJobs(state, batch);
    return isGroupedResult(state, jobs) && batchSlots(state, jobs, true).some((slot) => slot.job === job && slot.index === index);
};

const isResultGroupSuppressed = (state: StudioSessionState, jobs: readonly StudioJob[]): boolean => jobs.length > 0 && jobs.every((job) => removedResultImages(state, job.key).size >= jobCount(job) && isTaskTerminal(job.task));

const batchOutputsHidden = (state: StudioSessionState, jobs: readonly StudioJob[]): boolean => jobs.every((job) => isRejectedSubmission(job) || resultSlotCount(state, job) === 0);

const batchCompact = (jobs: readonly StudioJob[]): boolean => jobs.every(compactOutputs);

const batchTitle = (jobs: readonly StudioJob[]): string => {
    const [only] = jobs;
    if (jobs.length === 1 && only !== undefined) return jobTitle(only);
    const titles = distinct(jobs.map(jobTitle));
    const [first] = titles;
    if (first === undefined) return '';
    return titles.length === 1 ? first : i18n.plural('studio.job.batchTitle', titles.length - 1, { title: first, count: i18n.formatNumber(titles.length - 1) });
};

const batchMeta = (jobs: readonly StudioJob[], catalog: StudioCatalog | null, showCount = true): string => {
    const [only] = jobs;
    if (jobs.length === 1 && only !== undefined) return jobMeta(only, catalog, showCount);
    const count = jobs.reduce((total, job) => total + jobCount(job), 0);
    const parts = [i18n.plural('studio.job.imagesMeta', count, { operation: joinUnits(distinct(jobs.map((job) => operationTitle(jobOperation(job))))), count: i18n.formatNumber(count) })];
    const models = distinct(jobs.map((job) => jobModelLabel(job, catalog) ?? ''));
    if (models.length > 0) parts.push(joinUnits(models));
    if (jobs.some(isChatJob)) parts.push(i18n.t('studio.job.fromChat'));
    const saved = jobs.map(jobSavedCount);
    if (saved.some((value) => value !== null))
        parts.push(
            savedProgressLabel(
                saved.reduce<number>((total, value) => total + (value ?? 0), 0),
                count
            )
        );
    return parts.join(' · ');
};

const batchTime = (jobs: readonly StudioJob[], nowMs: number): string => {
    const [only] = jobs;
    if (jobs.length === 1 && only !== undefined) return jobTime(only, nowMs);
    const started = Math.min(...jobs.map((job) => jobStartedAt(job, nowMs)));
    const settled = jobs.map((job) => (isJobActive(job) ? null : (jobSettledAt(job) ?? jobStartedAt(job, nowMs))));
    if (settled.every((value): value is number => value !== null)) return formatWholeDurationFromMs(Math.max(...settled) - started);
    return formatWholeDurationFromMs(nowMs - started);
};

export { batchCompact, batchDeletable, batchDeletionTargets, batchMeta, batchOutputsHidden, batchRunActive, batchSlots, batchTime, batchTitle, hasGroupedResultSlot, isGroupedResult, isRejectedSubmission, isResultGroupSuppressed };
export type { StudioBatchSlot };
