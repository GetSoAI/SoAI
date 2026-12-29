/* SoAI - Navigation-owned route data warmup [frontend/assets/ts/core/routing/router/routeDataWarmup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureStreamManagerReady } from '@core/realtime/streammanager/readiness.ts';
import type { ErrorHandlerService, StreamManagerService } from '@core/routing/router/routerDependencies.ts';
import type { RouteDefinition } from '@core/routing/router/types.ts';
import { filterTrimmedStringArrayValue } from '@core/types/payloadArrayReaders.ts';

const warmRouteData = (streamManager: StreamManagerService, errorHandler: Pick<ErrorHandlerService, 'warn'>, route: RouteDefinition, signal: AbortSignal): void => {
    const request = route.data;
    if (!request || signal.aborted) return;
    const targets = Array.from(new Set([...filterTrimmedStringArrayValue(request.streams), ...filterTrimmedStringArrayValue(request.resources)]));
    if (!targets.length) return;

    void ensureStreamManagerReady(streamManager, { allowDiscovery: true, signal })
        .then(async () => {
            if (signal.aborted) return;
            await Promise.all(
                targets.map(async (name) => {
                    try {
                        await streamManager.ensureResourceStarted(name, { signal });
                    } catch (error) {
                        const runtimeError = ensureError(error);
                        if (isAbortError(runtimeError) && signal.aborted) return;
                        errorHandler.warn('Router', `Route data warmup failed for ${name}`, runtimeError);
                    }
                })
            );
        })
        .catch((error) => {
            const runtimeError = ensureError(error);
            if (isAbortError(runtimeError) && signal.aborted) return;
            errorHandler.warn('Router', 'Route data warmup failed', runtimeError);
        });
};

export { warmRouteData };
