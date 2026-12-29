/* SoAI - Logging feature adapters [frontend/assets/ts/features/logging/logstreamservice/adapters.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getStreamRuntime } from '@core/realtime/streammanager/public.ts';
import { ensureStreamManagerReady } from '@core/realtime/streammanager/readiness.ts';
import { isFunction } from '@core/typeGuards.ts';
import { raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';
import { isLogStreamManager } from '@features/logging/logstreamservice/guards.ts';
import type { LogApi, StreamManagerWithLogs } from '@features/logging/logstreamservice/types.ts';

interface ApiState {
    api: LogApi | null;
}

interface StreamManagerState {
    streamManager: StreamManagerWithLogs | null;
}

interface StreamManagerReadyDependencies {
    ensureDeclaredResources: () => Promise<void>;
    signal: AbortSignal;
}

const ensureLogApiReady = async (state: ApiState, signal?: AbortSignal): Promise<LogApi> => {
    const api = state.api;
    if (!api) {
        throw new Error('API client is unavailable for LogStreamService');
    }
    if (isFunction(api.whenReady)) {
        const ready = api.whenReady({ allowDiscovery: true, ...(signal ? { signal } : {}) });
        await (signal ? raceWithAbortSignal(ready, signal) : ready);
    }
    return api;
};

const resolveLogStreamManager = (state: StreamManagerState): StreamManagerWithLogs => {
    if (!state.streamManager) {
        const manager = getStreamRuntime();
        if (!isLogStreamManager(manager)) {
            throw new Error('Stream runtime must expose log resource, subscription, and connection owners before LogStreamService');
        }
        state.streamManager = manager;
    }
    return state.streamManager;
};

const ensureLogStreamManagerReady = async (state: StreamManagerState, dependencies: StreamManagerReadyDependencies): Promise<StreamManagerWithLogs> => {
    await raceWithAbortSignal(dependencies.ensureDeclaredResources(), dependencies.signal);
    throwIfAborted(dependencies.signal);
    const manager = resolveLogStreamManager(state);
    await ensureStreamManagerReady(manager.resources, { allowDiscovery: true, signal: dependencies.signal });
    return manager;
};

export { ensureLogApiReady, ensureLogStreamManagerReady, resolveLogStreamManager };
