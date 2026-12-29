/* SoAI - Models page realtime refresh orchestration [frontend/assets/ts/pages/models/controllers/page/realtimeRefreshController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { decodeModelDiscoverySnapshot } from '@core/api/contracts/modelDiscoveryContracts.ts';
import { isAbortError, throwIfAborted } from '@core/errors/abort.ts';
import { isLifecycleCancellationError } from '@core/errors/lifecycleCancellation.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { MODELS, MODELS_DISCOVERY } from '@core/realtime/streammanager/resources/ids.ts';
import type { ResourceStatus } from '@core/realtime/streammanager/types.ts';
import type { StreamRuntimeOwners } from '@core/realtime/streammanager/streamManagerAccess.ts';
import type { EnsureCollectionStreamOptions } from '@core/routing/pages/pagetypes/public.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { refreshModelsPageRealtimeData } from '@pages/models/controllers/page/effects.ts';
import type { ModelsDiscoveryProjection } from '@pages/models/state/modelDiscoveryState.ts';

interface ModelsRealtimeRefreshHost {
    requireStreamManager: () => { refresh: (resource: string, options?: EnsureCollectionStreamOptions) => Promise<JsonValue | null> };
    initializeCollectionView: () => void;
    reapplyCollection: (options?: { shouldRender?: boolean; updateStats?: boolean; updateFilters?: boolean }) => void;
}

const refreshModelsPageRealtimeState = async (host: ModelsRealtimeRefreshHost, signal?: AbortSignal): Promise<void> => {
    await refreshModelsPageRealtimeData({
        refreshModelsCollection: async (): Promise<void> => {
            await host.requireStreamManager().refresh(MODELS, signal ? { allowDiscovery: true, signal } : { allowDiscovery: true });
            throwIfAborted(signal);
        },
        reapplyCollection: (options): void => {
            host.initializeCollectionView();
            host.reapplyCollection(options);
        }
    });
};

const subscribeModelsDiscovery = (stream: StreamRuntimeOwners, discovery: ModelsDiscoveryProjection, refreshProjection: () => void): (() => void) => {
    const controller = new AbortController();
    let appliedValue: JsonValue | null = null;
    const projection = new AnimationFrameRenderQueue<{ value: JsonValue | null; status: ResourceStatus }>({
        label: 'Models discovery projection',
        merge: (_previous, next) => next,
        render: ({ value, status }) => {
            const fresh = status === 'ready';
            const freshnessChanged = discovery.setFresh(fresh);
            let changed = false;
            if (value !== null && appliedValue !== value) {
                changed = discovery.accept(decodeModelDiscoverySnapshot(value));
                appliedValue = value;
            }
            if (!changed && !freshnessChanged) return;
            refreshProjection();
            const pending = discovery.awaitingCatalog;
            if (pending === null) return;
            void stream.resources
                .startResource(MODELS, { forceRefresh: true, signal: controller.signal })
                .then((catalog) => {
                    if (!controller.signal.aborted && catalog !== null && discovery.confirmCatalog(pending)) refreshProjection();
                })
                .catch((error) => {
                    if (!isAbortError(error) && !isLifecycleCancellationError(error)) errorHandler.warn('ModelsDiscovery', 'Catalog confirmation failed', error);
                });
        }
    });
    const unsubscribe = stream.subscriptions.subscribeResourceState(MODELS_DISCOVERY, (snapshot) => projection.schedule(snapshot));
    return () => {
        controller.abort();
        projection.dispose();
        unsubscribe();
    };
};

export { refreshModelsPageRealtimeState, subscribeModelsDiscovery };
export type { ModelsRealtimeRefreshHost };
