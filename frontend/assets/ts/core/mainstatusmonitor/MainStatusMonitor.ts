/* SoAI - Frontend main status monitor ownership [frontend/assets/ts/core/mainstatusmonitor/MainStatusMonitor.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { LifecycleModel } from '@core/LifecycleModel.ts';
import { requireMainStatusAuthManager } from '@core/mainstatusmonitor/auth.ts';
import { resolveMainStatusUpdate, resolveMainSnapshotState } from '@core/mainstatusmonitor/status.ts';
import { getStatusStream } from '@core/mainstatusmonitor/stream.ts';
import { MainStatusStreamBridge } from '@core/mainstatusmonitor/streamBridge.ts';
import { StatusSubscribers } from '@core/mainstatusmonitor/subscribers.ts';
import type { StatusCallback, StreamSnapshot } from '@core/mainstatusmonitor/types.ts';
import { createModuleLogger } from '@core/moduleContext.ts';
import type { SystemStatusResource } from '@core/realtime/streammanager/resourceRegistry.ts';
import { resolveKernelService } from '@core/runtime/runtimeContext.ts';
import { hasWebuiAction } from '@core/access/webuiPermissions.ts';

const log = createModuleLogger('MainStatusMonitor', { defaultLevel: 'warn' });

class MainStatusMonitor extends LifecycleModel {
    #bindDataHubPromise: Promise<boolean> | null = null;
    #dataHubBound: boolean = false;
    #generation: number = 0;
    #activityAbort: AbortController = new AbortController();
    #subscribers: StatusSubscribers;
    #streamBridge: MainStatusStreamBridge;

    currentState: string;
    initialFetchInFlight: Promise<null | void> | null;

    constructor() {
        super({ name: 'mainStatusMonitor', type: 'service' });
        this.#subscribers = new StatusSubscribers({
            logWarn: (message: string, error: Error): void => {
                log('warn', message, error);
            }
        });
        this.#streamBridge = new MainStatusStreamBridge();
        this.currentState = 'unknown';
        this.initialFetchInFlight = null;
    }

    #advanceGeneration(): number {
        this.#generation += 1;
        this.#activityAbort.abort();
        this.#activityAbort = new AbortController();
        return this.#generation;
    }

    #isGenerationActive(generation: number): boolean {
        return generation === this.#generation && !this.#activityAbort.signal.aborted;
    }

    #publishState(state: string): void {
        if (this.currentState === state) return;
        this.currentState = state;
        this.#subscribers.notify(this.currentState);
    }

    async initialize(): Promise<void> {
        if (this.isInitialized) return;
        if (this.isDestroyed) this.resetLifecycleState();
        await this.initializeLifecycle();
    }

    override async onInitialize(): Promise<void> {
        const generation = this.#generation;
        if (!requireMainStatusAuthManager().isAuthenticated || !(await hasWebuiAction('SYSTEM_STATUS_READ')) || !this.#isGenerationActive(generation)) return;
        void this.ensureDeclaredResources().catch((error) => {
            errorHandler.warn('MainStatusMonitor', 'Required stream resources declaration failed', error);
        });
        void this.bindDataHub().catch((error) => {
            errorHandler.warn('MainStatusMonitor', 'Initial status monitor bind failed', error);
        });
    }

    override getRequiredResources(): string[] {
        return [getStatusStream()];
    }

    async fetchInitialState(): Promise<null | void> {
        if (this.initialFetchInFlight) {
            return this.initialFetchInFlight;
        }
        const generation = this.#generation;
        const auth = requireMainStatusAuthManager();
        if (!auth.isAuthenticated) {
            return null;
        }
        const fetchInitialState = async (): Promise<null | void> => {
            if (!(await hasWebuiAction('SYSTEM_STATUS_READ'))) return null;
            if (!this.#isGenerationActive(generation)) return null;
            const manager = await this.#streamBridge.getReadyStreamManager(this.#activityAbort.signal);
            if (!this.#isGenerationActive(generation)) {
                return;
            }
            const statusStream = getStatusStream();
            const state = manager.resources.getResource(statusStream, { state: true });
            this.#handleSnapshot(state, generation);
            if (!this.#isGenerationActive(generation) || state?.status === 'ready') return;
            await manager.resources.ensureResourceStarted(statusStream, { throwOnError: false, signal: this.#activityAbort.signal });
            this.#handleSnapshot(manager.resources.getResource(statusStream, { state: true }), generation);
        };
        this.initialFetchInFlight = fetchInitialState()
            .catch((error) => {
                const runtimeError = ensureError(error);
                if (!this.#isGenerationActive(generation) || isAbortError(runtimeError)) return;
                throw runtimeError;
            })
            .finally(() => {
                if (generation === this.#generation) {
                    this.initialFetchInFlight = null;
                }
            });
        return this.initialFetchInFlight;
    }

    async bindStreamManager(): Promise<void> {
        const generation = this.#generation;
        this.disconnect();
        const bound = await this.#streamBridge.connect({
            generation,
            isGenerationActive: (generationValue) => this.#isGenerationActive(generationValue),
            signal: this.#activityAbort.signal,
            onSnapshot: (snapshot): void => this.#handleSnapshot(snapshot, generation)
        });
        if (!this.#isGenerationActive(generation)) {
            return;
        }
        this.#dataHubBound = bound;
    }

    #handleSnapshot(snapshot: StreamSnapshot | null, generation: number): void {
        if (this.#isGenerationActive(generation)) this.#publishState(resolveMainSnapshotState(snapshot, this.currentState));
    }

    handleStatusUpdate(value: SystemStatusResource, generation: number = this.#generation): void {
        if (!this.#isGenerationActive(generation)) {
            return;
        }
        const nextState = resolveMainStatusUpdate(value, this.currentState);
        if (nextState === null) {
            return;
        }
        this.#publishState(nextState);
    }

    subscribe(callback: StatusCallback): () => void {
        return this.#subscribers.subscribe(callback, this.currentState);
    }

    getCurrentState(): string {
        return this.currentState;
    }

    isConnectionHealthy(): boolean {
        return this.#streamBridge.isConnectionHealthy();
    }

    disconnect(): void {
        this.#streamBridge.disconnect();
        this.#dataHubBound = false;
    }

    override async onDestroy(): Promise<void> {
        this.reset();
        this.#subscribers.clear();
    }

    reset(): void {
        this.#advanceGeneration();
        this.disconnect();
        this.initialFetchInFlight = null;
        this.#streamBridge.reset();
        this.#bindDataHubPromise = null;
        this.#dataHubBound = false;
        this.#publishState('unknown');
    }

    bindDataHub(): Promise<boolean> {
        if (this.isDestroyed) {
            throw new Error('Main status monitor is destroyed');
        }
        if (this.#dataHubBound) {
            return Promise.resolve(true);
        }
        if (this.#bindDataHubPromise) {
            return this.#bindDataHubPromise;
        }
        const generation = this.#generation;
        const bindTask = async (): Promise<boolean> => {
            if (!requireMainStatusAuthManager().isAuthenticated) {
                return false;
            }
            if (!(await hasWebuiAction('SYSTEM_STATUS_READ'))) return false;
            if (!this.#isGenerationActive(generation)) {
                return false;
            }
            await this.bindStreamManager();
            if (!this.#isGenerationActive(generation) || !this.#dataHubBound) {
                return false;
            }
            this.#dataHubBound = true;
            return true;
        };
        const promise = Promise.resolve()
            .then(bindTask)
            .finally(() => {
                if (this.#bindDataHubPromise === promise) this.#bindDataHubPromise = null;
            });
        this.#bindDataHubPromise = promise;
        return this.#bindDataHubPromise;
    }
}

const createMainStatusMonitor = (): MainStatusMonitor => new MainStatusMonitor();

const getMainStatusMonitor = (): MainStatusMonitor => {
    const candidate = resolveKernelService('core.mainStatusMonitor');
    if (!(candidate instanceof MainStatusMonitor)) {
        throw new Error('core.mainStatusMonitor is not registered');
    }
    return candidate;
};
const resetMainStatusMonitor = (): void => {
    getMainStatusMonitor().reset();
};

export { MainStatusMonitor, createMainStatusMonitor, getMainStatusMonitor, resetMainStatusMonitor };
