/* SoAI - Shared task cancellation endpoint [frontend/assets/ts/core/api/endpoints/taskCancellation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeTaskCancellation, type TaskCancellationResponse } from '@core/api/contracts/systemContracts.ts';
import type { ApiClientContext } from '@core/api/types/apiClientContext.ts';
import { toTrimmedString } from '@core/normalize.ts';

const requestTaskCancellation = async (api: ApiClientContext, taskId: string, reason?: string): Promise<TaskCancellationResponse> => {
    const identity = toTrimmedString(taskId);
    if (identity === '') throw new Error('Task cancellation requires a taskId');
    const response = decodeTaskCancellation(await api.post(`/api/v1/tasks/${api.encodePathSegment(identity)}/cancel`, reason === undefined ? {} : { reason }));
    if (response.taskId !== identity) throw new TypeError('Task cancellation returned a different task identity');
    return response;
};

export { requestTaskCancellation };
