/* SoAI - Qualified log demand, passive cache and lifecycle ownership [frontend/assets/ts/features/logging/logstreamservice/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { isFunction } from '@core/typeGuards.ts';
import { LifecycleModel } from '@core/LifecycleModel.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { isLifecycleCancellationError } from '@core/errors/lifecycleCancellation.ts';
import type { LogLevel } from '@core/logvalidation/severity.ts';
import type { TelemetryFields } from '@core/telemetry/contracts.ts';
import { notifySubscribers, replayBufferToSubscriber, updateCurrentBufferSize, validateReplayLimit } from '@features/logging/logstreamservice/actions.ts';
import { cleanStr, DEFAULT_LOG_SOURCE, MODULE_ID } from '@features/logging/logstreamservice/constants.ts';
import { ensureLogStreamConnection } from '@features/logging/logstreamservice/connection.ts';
import { createLogStreamLogger, createLogStreamRuntimeDependencies } from '@features/logging/logstreamservice/contracts.ts';
import { buildSnapshotResolver, restoreBufferFromState } from '@features/logging/logstreamservice/effects.ts';
import { teardownStreamConnection, type StreamConnectionContext, type StreamUpdateContext } from '@features/logging/logstreamservice/events.ts';
import { ensureHistoricalCoverage } from '@features/logging/logstreamservice/historyExpansion.ts';
import { subscribeLogStreamMaintenance } from '@features/logging/logstreamservice/maintenance.ts';
import { createLogStreamMutableState, resetMutableStateAfterDestroy, type LogStreamMutableState } from '@features/logging/logstreamservice/state.ts';
import type { LogApi, LogStreamEvent, LogStreamListener, LogSubscriberOptions, StreamSubscriptionHandle } from '@features/logging/logstreamservice/types.ts';

class LogStream extends LifecycleModel {
    readonly #api: LogApi;
    private readonly dependencies;
    private readonly logger;
    readonly #states = new Map<string, LogStreamMutableState>();

    constructor(inputArguments: { api: LogApi }) {
        super({ name: MODULE_ID, type: 'service' });
        this.#api = inputArguments.api;
        this.dependencies = createLogStreamRuntimeDependencies();
        this.logger = createLogStreamLogger(this.dependencies.errorHandler);
    }

    override getRequiredResources(): string[] {
        return [];
    }

    subscribe(callback: LogStreamListener, options: LogSubscriberOptions = {}): () => void {
        if (this.isDestroyed) throw new Error('Cannot subscribe to a destroyed log stream');
        if (!isFunction(callback)) throw new Error('Log subscriber requires a callback');
        const source = cleanStr(options.source) ?? DEFAULT_LOG_SOURCE;
        const state = this.getSourceState(source, source === DEFAULT_LOG_SOURCE ? (options.minimumLevel ?? null) : null);
        const replayLimit = validateReplayLimit(this.dependencies.validator, options.replayLimit, this.logger);
        const owner = Symbol('log-subscriber');
        state.subscribers.set(callback, { replayLimit, owner });
        state.recovery.setLiveDemand(!state.recoverySuspended);
        state.maintenanceSubscription ??= subscribeLogStreamMaintenance(this.dependencies.maintenanceCoordinator, this.createStreamConnectionContext(state));
        updateCurrentBufferSize(state);
        try {
            if (state.policy && state.historyCurrent) callback({ type: 'policy', ...state.policy });
            if (state.historyCurrent && state.fulfilledHistoryLimit >= replayLimit) {
                replayBufferToSubscriber(state, callback, replayLimit);
                state.replayedSubscribers.add(callback);
            }
        } catch (error) {
            this.unsubscribe(state, callback, owner);
            throw error;
        }
        void this.ensureHistoricalCoverageForSource(state, replayLimit).catch((error) => {
            const normalized = ensureError(error);
            if (!isAbortError(normalized) && !isLifecycleCancellationError(normalized)) this.logger.logWarn('Log history preparation failed', normalized);
        });
        terminateHandledPromise(this.ensureConnection(state));
        let unsubscribed = false;
        return () => {
            if (unsubscribed) return;
            unsubscribed = true;
            this.unsubscribe(state, callback, owner);
        };
    }

    private unsubscribe(state: LogStreamMutableState, callback: LogStreamListener, owner: symbol): void {
        if (state.subscribers.get(callback)?.owner !== owner) return;
        state.subscribers.delete(callback);
        state.replayedSubscribers.delete(callback);
        if (state.subscribers.size > 0) {
            updateCurrentBufferSize(state);
            return;
        }
        state.recovery.setLiveDemand(false);
        this.teardownConnection(state);
        state.sourceAbort.abort();
        state.sourceAbort = new AbortController();
        state.maintenanceSubscription?.();
        state.maintenanceSubscription = null;
        state.pendingSnapshotExpansion = null;
        if (state.snapshotMeta.source !== DEFAULT_LOG_SOURCE) {
            resetMutableStateAfterDestroy(state);
            this.#states.delete(state.key);
        }
    }

    private async ensureConnection(state: LogStreamMutableState): Promise<StreamSubscriptionHandle | null> {
        return ensureLogStreamConnection({
            state,
            logger: this.logger,
            publishMetric: this.publishMetric,
            ensureDeclaredResources: async () => {
                await this.ensureDeclaredResources({ allowDiscovery: true, strict: true });
            },
            createStreamUpdateContext: () => this.createStreamUpdateContext(state),
            createStreamConnectionContext: (generation) => this.createStreamConnectionContext(state, generation)
        });
    }

    private teardownConnection(state: LogStreamMutableState): void {
        teardownStreamConnection(this.createStreamConnectionContext(state), state.connectionHandle, state.streamManager);
    }

    private createStreamUpdateContext(state: LogStreamMutableState): StreamUpdateContext {
        return {
            state,
            normalizer: this.dependencies.normalizer,
            validator: this.dependencies.validator,
            logger: this.logger,
            publishMetric: this.publishMetric,
            syncSharedBuffer: () => undefined
        };
    }

    private createStreamConnectionContext(state: LogStreamMutableState, connectionGeneration = state.connectionGeneration): StreamConnectionContext {
        return {
            state,
            connectionGeneration,
            logger: this.logger,
            publishMetric: this.publishMetric,
            notify: (event: LogStreamEvent) => notifySubscribers(state, event, this.logger, this.publishMetric),
            teardownConnection: () => this.teardownConnection(state),
            ensureConnection: () => this.ensureConnection(state),
            clearTimer: (timerId) => {
                if (timerId !== null && timerId !== undefined) this.lifecycleResources.clearTimer(timerId);
            },
            setTimer: (callback, delayMs) => this.lifecycleResources.setTimer(callback, delayMs)
        };
    }

    private async ensureHistoricalCoverageForSource(state: LogStreamMutableState, targetLimit: number): Promise<void> {
        await ensureHistoricalCoverage({ ...this.createStreamConnectionContext(state), validator: this.dependencies.validator }, targetLimit);
    }

    private getSourceState(source: string, minimumLevel: LogLevel | null): LogStreamMutableState {
        const key = JSON.stringify([source, minimumLevel]);
        const existing = this.#states.get(key);
        if (existing) return existing;
        const state = createLogStreamMutableState(source, minimumLevel);
        state.api = this.#api;
        if (source === DEFAULT_LOG_SOURCE && minimumLevel === null) {
            const resolver = buildSnapshotResolver(state, {
                normalizeLogEntry: (entry) => this.dependencies.normalizer.normalizeLogEntry(entry),
                logger: { logWarn: this.logger.logWarn }
            });
            restoreBufferFromState(state, this.dependencies.stateService, resolver);
        }
        this.#states.set(key, state);
        return state;
    }

    private readonly publishMetric = (metric: string, value: number, tags: TelemetryFields): void => {
        this.dependencies.telemetry.publishMetric(metric, value, tags);
    };

    override async onDestroy(): Promise<void> {
        for (const state of this.#states.values()) {
            this.teardownConnection(state);
            state.maintenanceSubscription?.();
            resetMutableStateAfterDestroy(state);
        }
        this.#states.clear();
    }
}

export { LogStream };
