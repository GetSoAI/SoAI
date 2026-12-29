/* SoAI - Models feature model catalog change wait [frontend/assets/ts/features/models/providerform/modelCatalogChange.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { signalAborted } from '@core/lifecycle/abortSignals.ts';
import { WEBSOCKET_EVENT_CONTRACTS } from '@core/realtime/eventcontracts/registry.ts';
import { subscribeManagedWebSocketContract } from '@core/realtime/websocketBatchSubscription.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { createDeferred } from '@core/runtime/deferred.ts';

const waitForModelCatalogChange = (signal: AbortSignal): Promise<void> => {
    const completion = createDeferred<void>();
    const resources = new ResourceTracker();
    let timerId: number | null = null;
    let settled = false;
    let unsubscribe: (() => void) | null = null;
    const finish = (): void => {
        if (settled) return;
        settled = true;
        signal.removeEventListener('abort', finish);
        if (timerId !== null) resources.clearTimer(timerId);
        const dispose = unsubscribe;
        unsubscribe = null;
        try {
            dispose?.();
            completion.resolve();
        } catch (error) {
            completion.reject(ensureError(error));
        }
    };
    signal.addEventListener('abort', finish, { once: true });
    if (signalAborted(signal)) {
        finish();
        return completion.promise;
    }
    try {
        timerId = resources.setTimeout(finish, 30_000);
        const dispose = subscribeManagedWebSocketContract({ label: 'ModelsProviderDiscovery', contract: WEBSOCKET_EVENT_CONTRACTS.model.databaseChanged, handler: finish, signal });
        if (settled) dispose();
        else unsubscribe = dispose;
    } catch (error) {
        finish();
        throw error;
    }
    return completion.promise;
};

export { waitForModelCatalogChange };
