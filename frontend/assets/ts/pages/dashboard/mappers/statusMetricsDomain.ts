/* SoAI - Dashboard page status metrics domain [frontend/assets/ts/pages/dashboard/mappers/statusMetricsDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isFiniteNumber, isObject } from '@core/typeGuards.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { resolveMetricsTotalTokens, type Metrics } from '@features/metrics/public.ts';

interface DashboardStatusMetrics {
    installedPlugins: number;
    installedModels: number;
    totalTokens: number;
    uptimeSeconds: number;
    sessionStartMs: number | null;
    completedRequests: number;
    failedRequests: number;
    completedFingerprintValue: JsonValue | undefined;
    failedFingerprintValue: JsonValue | undefined;
}

const readDashboardGenesisNumber = (metrics: JsonValue | null | undefined, field: string): number | null => {
    const genesis = isObject(metrics) ? metrics['genesis'] : null;
    const value = isObject(genesis) ? genesis[field] : null;
    return isFiniteNumber(value) ? value : null;
};

const resolveDashboardUptimeSeconds = (metrics: JsonValue | null | undefined): number => (readDashboardGenesisNumber(metrics, 'currentSessionMs') ?? 0) / 1000;

const toMetrics = (metrics: JsonValue): Metrics => (isObject(metrics) ? metrics : {});

const resolveDashboardStatusMetrics = (metrics: JsonValue, installedPlugins: number, installedModels: number): DashboardStatusMetrics => {
    const metricsObject = isObject(metrics) ? metrics : {};
    const director = metricsObject['director'];
    const directorObject = isObject(director) ? director : {};
    const requests = directorObject['requests'];
    const requestsObject = isObject(requests) ? requests : {};
    const completedFingerprintValue = requestsObject['completed'];
    const failedFingerprintValue = requestsObject['failed'];
    return {
        installedPlugins,
        installedModels,
        totalTokens: resolveMetricsTotalTokens(toMetrics(metrics)),
        uptimeSeconds: resolveDashboardUptimeSeconds(metricsObject),
        sessionStartMs: readDashboardGenesisNumber(metricsObject, 'currentSessionStartTimestampMs'),
        completedRequests: Number(completedFingerprintValue ?? 0) || 0,
        failedRequests: Number(failedFingerprintValue ?? 0) || 0,
        completedFingerprintValue,
        failedFingerprintValue
    };
};

export { resolveDashboardStatusMetrics, resolveDashboardUptimeSeconds };
export type { DashboardStatusMetrics };
