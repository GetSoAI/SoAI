/* SoAI - Accepted task operation index queries [frontend/assets/ts/core/realtime/streammanager/actions/trackedTaskQueries.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { normalizeTaskStatusText } from '@core/tasks/operationPayloads.ts';
import { toTrimmedString } from '@core/normalize.ts';
import type { OperationMetadata } from '@core/realtime/streammanager/types.ts';

const RUNNING_STATUSES = new Set(['dispatched', 'working', 'processing', 'input_required']);

const hasActiveTrackedOperationType = (trackedTasks: ReadonlyMap<string, OperationMetadata>, types: string | readonly string[], runningOnly = false): boolean => {
    for (const metadata of trackedTasks.values()) {
        const operationType = toTrimmedString(metadata.type);
        if (operationType && (typeof types === 'string' ? types === operationType : types.includes(operationType)) && (!runningOnly || RUNNING_STATUSES.has(normalizeTaskStatusText(metadata.taskStatus)))) return true;
    }
    return false;
};

export { hasActiveTrackedOperationType };
