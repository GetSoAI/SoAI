/* SoAI - Frontend realtime service ownership [frontend/assets/ts/core/realtime/RealtimeService.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { MODELS, PLUGINS } from '@core/realtime/streammanager/resources/ids.ts';
import { deleteOwnerState, ensureManager, ensureResourceStarted, getOwnerState, normalizeIdentifier, type RealtimeIdentifier } from '@core/realtime/state.ts';
import { resolveKernelService } from '@core/runtime/runtimeContext.ts';

const REALTIME_SERVICE_ID = 'core.realtime';

class RealtimeService {
    initialized: boolean;

    constructor() {
        this.initialized = false;
    }

    fetchModels(): Promise<void> {
        return ensureResourceStarted(MODELS);
    }

    fetchPlugins(): Promise<void> {
        return ensureResourceStarted(PLUGINS);
    }

    stop(owner: WeakKey, key: string | null = null): void {
        if (!owner) {
            return;
        }
        const state = getOwnerState(owner);
        if (!state) {
            return;
        }
        if (key) {
            const subscription = state.subscriptions.get(key);
            subscription?.stop();
            state.subscriptions.delete(key);
            return;
        }
        state.subscriptions.forEach((subscription) => subscription.stop());
        state.subscriptions.clear();
    }

    dispose(owner: WeakKey): void {
        if (!owner) {
            return;
        }
        const state = getOwnerState(owner);
        if (!state) {
            return;
        }
        state.subscriptions.forEach((subscription) => subscription.stop());
        state.subscriptions.clear();
        deleteOwnerState(owner);
    }

    unsubscribe(identifier: RealtimeIdentifier): void {
        const id = normalizeIdentifier(identifier);
        ensureManager().unsubscribe?.(id);
    }

    reset(): void {
        this.initialized = false;
    }
}

const createRealtimeService = (): RealtimeService => new RealtimeService();

const requireRealtimeService = (): RealtimeService => {
    const candidate = resolveKernelService(REALTIME_SERVICE_ID);
    if (!(candidate instanceof RealtimeService)) {
        throw new Error(`${REALTIME_SERVICE_ID} has not been registered`);
    }
    return candidate;
};

export { RealtimeService, createRealtimeService, requireRealtimeService };
