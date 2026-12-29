/* SoAI - Dashboard page status activity session [frontend/assets/ts/pages/dashboard/services/statusActivitySession.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import type { MetricsHistoryPayload } from '@core/realtime/metricsHistoryContracts.ts';
import { serverEpochMs } from '@core/time/clock.ts';
import { METRIC_HISTORY_KEYS, requestMetricsHistory } from '@features/metrics/public.ts';

type DashboardStatusActivityMetric = 'completed' | 'failed' | 'tokens';

type DashboardStatusActivityCounters = Readonly<Record<DashboardStatusActivityMetric, number>>;

interface DashboardStatusActivitySeries {
    values: readonly number[];
    online: readonly boolean[];
}

type DashboardStatusActivityView = { state: 'loading' | 'unavailable' } | { state: 'ready'; startMs: number; series: Readonly<Record<DashboardStatusActivityMetric, DashboardStatusActivitySeries>> };

interface DashboardStatusActivityWindow {
    startMs: number;
    series: Readonly<Record<DashboardStatusActivityMetric, DashboardStatusActivitySeries>>;
    baselines: DashboardStatusActivityCounters | null;
}

interface DashboardStatusActivitySessionDependencies {
    requestRender: () => void;
    isDestroyed: () => boolean;
    logDebug: (message: string, detail?: Error) => void;
}

const STATUS_ACTIVITY_INTERVAL_MS = 3_600_000;
const STATUS_ACTIVITY_SLOT_COUNT = 24;
const STATUS_ACTIVITY_METRIC_KEYS: Readonly<Record<DashboardStatusActivityMetric, string>> = {
    completed: 'director.requests.completed',
    failed: 'director.requests.failed',
    tokens: METRIC_HISTORY_KEYS.tokens
};

const resolveStatusActivityWindowStartMs = (nowMs: number): number => (Math.floor(nowMs / STATUS_ACTIVITY_INTERVAL_MS) - (STATUS_ACTIVITY_SLOT_COUNT - 1)) * STATUS_ACTIVITY_INTERVAL_MS;

const mapStatusActivitySeries = (payload: MetricsHistoryPayload, startMs: number): DashboardStatusActivitySeries => {
    const values = Array.from({ length: STATUS_ACTIVITY_SLOT_COUNT }, () => 0);
    const online = Array.from({ length: STATUS_ACTIVITY_SLOT_COUNT }, () => false);
    payload.timestampsMs.forEach((timestampMs, index): void => {
        const slot = Math.round((timestampMs - startMs) / STATUS_ACTIVITY_INTERVAL_MS);
        if (slot < 0 || slot >= STATUS_ACTIVITY_SLOT_COUNT) return;
        values[slot] = Math.max(0, payload.values[index] ?? 0);
        online[slot] = (payload.sampleCounts?.[index] ?? 0) > 0;
    });
    return { values, online };
};

const resolveLiveDelta = (counter: number, baseline: number): number => (counter >= baseline ? counter - baseline : counter);

class DashboardStatusActivitySession {
    readonly #dependencies: DashboardStatusActivitySessionDependencies;
    #window: DashboardStatusActivityWindow | null = null;
    #failed = false;
    #windowKey: string | null = null;
    #controller: AbortController | null = null;
    #sequence = 0;

    constructor(dependencies: DashboardStatusActivitySessionDependencies) {
        this.#dependencies = dependencies;
    }

    resolve(counters: DashboardStatusActivityCounters, sessionStartMs: number | null): DashboardStatusActivityView {
        const startMs = resolveStatusActivityWindowStartMs(serverEpochMs());
        const windowKey = `${String(startMs)}:${String(sessionStartMs)}`;
        if (windowKey !== this.#windowKey) {
            this.#windowKey = windowKey;
            terminateHandledPromise(this.#load(startMs));
        }
        const loaded = this.#window;
        if (this.#failed) return { state: 'unavailable' };
        if (!loaded) return { state: 'loading' };
        const baselines = (loaded.baselines ??= counters);
        const lastSlot = STATUS_ACTIVITY_SLOT_COUNT - 1;
        const projectSeries = (metric: DashboardStatusActivityMetric): DashboardStatusActivitySeries => {
            const history = loaded.series[metric];
            const liveDelta = resolveLiveDelta(counters[metric], baselines[metric]);
            return { values: history.values.map((value, slot) => (slot === lastSlot ? value + liveDelta : value)), online: history.online.map((isOnline, slot) => isOnline || slot === lastSlot) };
        };
        return { state: 'ready', startMs: loaded.startMs, series: { completed: projectSeries('completed'), failed: projectSeries('failed'), tokens: projectSeries('tokens') } };
    }

    destroy(): void {
        this.#sequence += 1;
        this.#controller?.abort();
        this.#controller = null;
    }

    async #load(startMs: number): Promise<void> {
        this.#sequence += 1;
        const sequence = this.#sequence;
        this.#controller?.abort();
        const controller = new AbortController();
        this.#controller = controller;
        try {
            const requestSeries = async (metric: DashboardStatusActivityMetric): Promise<DashboardStatusActivitySeries> => mapStatusActivitySeries(await requestMetricsHistory({ metricKey: STATUS_ACTIVITY_METRIC_KEYS[metric], startTsMs: startMs, endTsMs: startMs + STATUS_ACTIVITY_SLOT_COUNT * STATUS_ACTIVITY_INTERVAL_MS, points: STATUS_ACTIVITY_SLOT_COUNT, intervalMs: STATUS_ACTIVITY_INTERVAL_MS, aggregation: 'delta' }, controller.signal), startMs);
            const [completed, failed, tokens] = await Promise.all([requestSeries('completed'), requestSeries('failed'), requestSeries('tokens')]);
            if (sequence !== this.#sequence) return;
            this.#window = { startMs, series: { completed, failed, tokens }, baselines: null };
            this.#failed = false;
        } catch (error) {
            if (sequence !== this.#sequence || isAbortError(error)) return;
            this.#window = null;
            this.#failed = true;
            this.#dependencies.logDebug('Dashboard status activity history failed', ensureError(error));
        } finally {
            if (this.#controller === controller) this.#controller = null;
        }
        if (!this.#dependencies.isDestroyed()) this.#dependencies.requestRender();
    }
}

export { DashboardStatusActivitySession, STATUS_ACTIVITY_INTERVAL_MS, STATUS_ACTIVITY_SLOT_COUNT };
export type { DashboardStatusActivityCounters, DashboardStatusActivityMetric, DashboardStatusActivitySeries, DashboardStatusActivityView };
