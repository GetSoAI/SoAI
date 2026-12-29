/* SoAI - Output metadata retained for standalone Results [frontend/assets/ts/pages/studio/state/resultOutputRecordsDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { raceWithAbortSignal } from '@core/errors/abort.ts';
import type { StudioOutput } from '@core/api/contracts/studioContracts.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';

const readsByJob = new WeakMap<StudioJob, Map<string, Promise<readonly StudioOutput[]>>>();

const readResultOutputPage = (job: StudioJob, key: string, signal: AbortSignal, read: () => Promise<readonly StudioOutput[]>): Promise<readonly StudioOutput[]> => {
    let pending = readsByJob.get(job);
    if (pending === undefined) {
        pending = new Map();
        readsByJob.set(job, pending);
    }
    const requests = pending;
    const request =
        requests.get(key) ??
        read().finally(() => {
            requests.delete(key);
        });
    requests.set(key, request);
    return raceWithAbortSignal(request, signal);
};

const recordsByJob = new WeakMap<StudioJob, Map<number, StudioOutput | null>>();

const retainResultOutput = (job: StudioJob, index: number, output: StudioOutput | null): void => {
    let records = recordsByJob.get(job);
    if (records === undefined) {
        records = new Map();
        recordsByJob.set(job, records);
    }
    records.set(index, output);
};

const retainedResultOutput = (job: StudioJob, index: number): StudioOutput | null => recordsByJob.get(job)?.get(index) ?? null;
const retainedResultIndices = (job: StudioJob): Iterable<number> => recordsByJob.get(job)?.keys() ?? [];
const releaseResultOutput = (job: StudioJob, index: number): void => {
    recordsByJob.get(job)?.delete(index);
};

export { readResultOutputPage, releaseResultOutput, retainedResultIndices, retainedResultOutput, retainResultOutput };
