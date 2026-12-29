/* SoAI - Logging feature history expansion [frontend/assets/ts/features/logging/logstreamservice/historyExpansion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { LogDataValidator } from '@core/logvalidation/public.ts';
import { validateReplayLimit, type LogStreamLogger } from '@features/logging/logstreamservice/actions.ts';
import { MAX_BUFFER_SIZE } from '@features/logging/logstreamservice/constants.ts';
import { restartRealtimeHistoryWindow } from '@features/logging/logstreamservice/realtimeHistoryRefresh.ts';
import type { LogStreamMutableState } from '@features/logging/logstreamservice/state.ts';
import type { StreamSubscriptionHandle } from '@features/logging/logstreamservice/types.ts';

interface HistoryExpansionRuntime {
    state: LogStreamMutableState;
    validator: LogDataValidator;
    logger: LogStreamLogger;
    ensureConnection: () => Promise<StreamSubscriptionHandle | null>;
    clearTimer: (timerId: number | null | undefined) => void;
}

const ensureHistoricalCoverage = async (runtime: HistoryExpansionRuntime, targetLimit: number): Promise<void> => {
    const bound = Math.min(validateReplayLimit(runtime.validator, targetLimit, runtime.logger), MAX_BUFFER_SIZE);
    if (runtime.state.historyCurrent && runtime.state.fulfilledHistoryLimit >= bound) return;
    if (runtime.state.pendingSnapshotExpansion && runtime.state.pendingSnapshotExpansion.limit >= bound) {
        await runtime.state.pendingSnapshotExpansion.promise;
        return;
    }
    if (!runtime.state.historyCurrent && runtime.state.connectionHistoryLimit >= bound && (runtime.state.connectionHandle || runtime.state.connectPromise)) return;
    const signal = runtime.state.sourceAbort.signal;
    const task = (async (): Promise<void> => {
        if (runtime.state.connectPromise) await runtime.state.connectPromise;
        if (runtime.state.subscribers.size === 0 || signal.aborted) return;
        const required = Math.min(bound, runtime.state.currentBufferSize);
        if (runtime.state.historyCurrent && runtime.state.fulfilledHistoryLimit >= required) return;
        if (!runtime.state.historyCurrent && runtime.state.connectionHistoryLimit >= required) return;
        if (runtime.state.connectionHandle && (runtime.state.connectionHistoryLimit < required || runtime.state.fulfilledHistoryLimit < required)) {
            await restartRealtimeHistoryWindow(runtime);
        } else {
            await runtime.ensureConnection();
        }
    })();
    runtime.state.pendingSnapshotExpansion = { limit: bound, promise: task };
    try {
        await task;
    } finally {
        if (runtime.state.pendingSnapshotExpansion?.promise === task) runtime.state.pendingSnapshotExpansion = null;
    }
};

export { ensureHistoricalCoverage };
export type { HistoryExpansionRuntime };
