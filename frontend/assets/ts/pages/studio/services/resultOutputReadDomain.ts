/* SoAI - Read one Studio output through its owning page [frontend/assets/ts/pages/studio/services/resultOutputReadDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioOutput } from '@core/api/contracts/studioContracts.ts';
import { createAbortError } from '@core/errors/abort.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { outputAfterFor, type JobsController } from '@pages/studio/controllers/JobsController.ts';
import { readResultOutputPage } from '@pages/studio/state/resultOutputRecordsDomain.ts';

const readResultOutput = async (host: StudioPageHost, jobs: JobsController, job: StudioJob, index: number, signal: AbortSignal, verify = false): Promise<StudioOutput | null> => {
    const taskId = job.taskId;
    if (taskId === null) return null;
    const cursor = outputAfterFor(index);
    const revision = job.task?.updatedAtMs;
    const outputs = await readResultOutputPage(job, `${cursor}:${String(revision)}:${verify}`, signal, async () => {
        const owner = host.signal();
        const detail = job.detail ?? (await host.api.studio.get(taskId, { signal: owner }));
        if (detail.taskId !== taskId) throw new TypeError('Studio returned a different job identity');
        const read = await jobs.readOutputPage(detail, cursor, verify, owner);
        return read.page.pagedOutputs ?? (!read.detail.imageUnavailable ? read.detail.outputs : []);
    });
    if (!host.isCurrent() || jobs.byTask(taskId) !== job || job.task?.updatedAtMs !== revision) throw createAbortError();
    if (job.task?.imageUnavailable) return null;
    return outputs.find((output) => output.index === index) ?? null;
};

export { readResultOutput };
