/* SoAI - Shared background tasks service [frontend/assets/ts/core/backgroundtasks/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import { createAbortError, raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';
import { EXCLUDED_ROUTES } from '@core/backgroundtasks/constants.ts';
import { applyBackgroundRoute, initializeBackgroundTasks, refreshBackgroundTasks, resetBackgroundState } from '@core/backgroundtasks/actions.ts';
import type { BackgroundTasksInitializationOptions, BackgroundTasksRuntime } from '@core/backgroundtasks/internalContracts.ts';
import type { BackgroundRoute } from '@core/backgroundtasks/types.ts';

interface BackgroundTasksService {
    initialize: (options?: BackgroundTasksInitializationOptions) => Promise<void>;
    applyForRoute: (route: BackgroundRoute) => void;
    refresh: () => Promise<void>;
    reset: () => void;
}

const createBackgroundTasksRuntime = (): BackgroundTasksRuntime => ({
    contentReadiness: null,
    animationTimerId: null,
    selection: { type: 'none' },
    initialized: false,
    animationShown: false,
    excludedRoutes: new Set(EXCLUDED_ROUTES),
    navigationUnsubscribe: null,
    releasePlaybackPolicy: null
});

class BackgroundTasks implements BackgroundTasksService {
    #runtime: BackgroundTasksRuntime;
    #initialization: Promise<void> | null = null;
    readonly #scope = new LifecycleScope();
    #lifetime = this.#scope.begin('background-document');
    #queue: Promise<void> = Promise.resolve();
    #route: BackgroundRoute | undefined;

    constructor() {
        this.#runtime = createBackgroundTasksRuntime();
    }

    #replaceGeneration(reason: string): void {
        this.#lifetime = this.#scope.begin(reason);
        this.#queue = Promise.resolve();
        this.#initialization = null;
    }

    #enqueue(operation: (signal: AbortSignal) => Promise<void>): Promise<void> {
        const lifetime = this.#lifetime;
        const execute = async (): Promise<void> => {
            throwIfAborted(lifetime.signal);
            await operation(lifetime.signal);
            throwIfAborted(lifetime.signal);
        };
        const task = this.#queue.then(execute, execute);
        this.#queue = task;
        return task;
    }

    initialize(options: BackgroundTasksInitializationOptions = {}): Promise<void> {
        if (options.signal?.aborted) return Promise.reject(createAbortError());
        if (this.#runtime.initialized && !this.#initialization && options.force !== true) return Promise.resolve();
        if (options.force === true) this.#replaceGeneration('background-reinitialize');
        if (!this.#initialization) {
            const task = this.#enqueue(async (signal) => {
                await initializeBackgroundTasks(this.#runtime, { force: options.force, signal });
                throwIfAborted(signal);
                applyBackgroundRoute(this.#runtime, this.#route);
            }).finally(() => {
                if (this.#initialization === task) this.#initialization = null;
            });
            this.#initialization = task;
        }
        return options.signal ? raceWithAbortSignal(this.#initialization, options.signal) : this.#initialization;
    }

    applyForRoute(route: BackgroundRoute): void {
        this.#route = route;
        if (this.#runtime.initialized && !this.#initialization) {
            applyBackgroundRoute(this.#runtime, route);
        }
    }

    refresh(): Promise<void> {
        return this.#enqueue((signal) => refreshBackgroundTasks(this.#runtime, signal));
    }

    reset(): void {
        this.#replaceGeneration('background-reset');
        this.#route = undefined;
        if (this.#runtime.navigationUnsubscribe) {
            this.#runtime.navigationUnsubscribe();
        }
        this.#runtime.navigationUnsubscribe = null;
        this.#runtime.initialized = false;
        this.#runtime.animationShown = false;
        this.#runtime.excludedRoutes = new Set(EXCLUDED_ROUTES);
        resetBackgroundState(this.#runtime);
    }
}

let backgroundTasksInstance: BackgroundTasks | null = null;

const getBackgroundTasks = (): BackgroundTasksService => {
    if (!backgroundTasksInstance) {
        backgroundTasksInstance = new BackgroundTasks();
    }
    return backgroundTasksInstance;
};

const resetBackgroundTasksInstance = (): void => {
    if (backgroundTasksInstance) {
        backgroundTasksInstance.reset();
        backgroundTasksInstance = null;
    }
};

export { getBackgroundTasks, resetBackgroundTasksInstance };
