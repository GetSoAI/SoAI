/* SoAI - Directory listing task completion observation [frontend/assets/ts/core/fileexplorerbrowser/directoryListingTask.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError } from '@core/apiError.ts';
import { raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';
import { createTaskFailureError } from '@core/errors/operationFailure.ts';
import type { FileBrowserTaskObserver } from '@core/fileexplorerbrowser/types.ts';
import type { StreamActionResult } from '@core/realtime/streammanager/types.ts';
import { isJsonObject } from '@core/types/jsonValues.ts';

const awaitDirectoryListingTask = async (trackTask: (taskId: string) => StreamActionResult, taskId: string, signal: AbortSignal): Promise<void> => {
    throwIfAborted(signal);
    const task = trackTask(taskId);
    try {
        const terminalPayload = await raceWithAbortSignal(task.finished, signal);
        if (!isJsonObject(terminalPayload) || terminalPayload['success'] !== true) {
            const failure = createTaskFailureError(terminalPayload, 'Directory indexing failed.');
            if (failure.errorCode === null) throw failure;
            throw new APIError(failure.errorCode, failure.message, { code: failure.code ?? failure.errorType ?? '', taskId, cause: failure });
        }
    } finally {
        task.close?.();
    }
};

interface DirectoryListingTaskRuntime {
    readonly tasks: { trackAcceptedTask(taskId: string): StreamActionResult };
}

const createDirectoryListingTaskObserver =
    (ensureRuntime: () => Promise<DirectoryListingTaskRuntime>): FileBrowserTaskObserver =>
    async (taskId, signal) => {
        const runtime = await raceWithAbortSignal(ensureRuntime(), signal);
        await awaitDirectoryListingTask((acceptedTaskId) => runtime.tasks.trackAcceptedTask(acceptedTaskId), taskId, signal);
    };

export { awaitDirectoryListingTask, createDirectoryListingTaskObserver };
export type { DirectoryListingTaskRuntime };
