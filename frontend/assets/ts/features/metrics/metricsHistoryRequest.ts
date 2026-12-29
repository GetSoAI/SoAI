/* SoAI - Frontend metrics history request [frontend/assets/ts/features/metrics/metricsHistoryRequest.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { serializeSystemMetricsHistoryRequest, type SystemMetricsHistoryRequest } from '@core/api/contracts/systemMetricsRequestContracts.ts';
import { decodeMetricsHistoryPayload, type MetricsHistoryPayload } from '@core/realtime/metricsHistoryContracts.ts';
import { requestWebSocketSnapshotRecord } from '@core/websocketclient/snapshotPayload.ts';

const requestMetricsHistory = async (request: SystemMetricsHistoryRequest, signal: AbortSignal): Promise<MetricsHistoryPayload> => {
    const payload = await requestWebSocketSnapshotRecord('system.metrics.history', serializeSystemMetricsHistoryRequest(request), { signal });
    const response = decodeMetricsHistoryPayload(payload);
    if (response.metadata.metricKey !== request.metricKey || response.metadata.aggregation !== request.aggregation || response.aggregation !== request.aggregation) {
        throw new TypeError('Metrics history response does not match its request');
    }
    if (response.intervalMs !== response.metadata.intervalMs) throw new TypeError('Metrics history interval differs between payload and metadata');
    return response;
};

export { requestMetricsHistory };
