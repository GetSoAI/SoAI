/* SoAI - Model detail page control layer effects events [frontend/assets/ts/pages/modeldetail/controllers/page/effects/events.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { createModuleLogger } from '@core/runtime/runtimeContext.ts';
import { unwrap } from '@core/realtime/streammanager/resources/normalizers.ts';
import { isArray } from '@core/typeGuards.ts';
import type { ModelDetailEffectsHost } from '@pages/modeldetail/controllers/page/effects/types.ts';
import { refreshModelDetailParameters } from '@pages/modeldetail/controllers/page/effects/parameterSnapshotRuntime.ts';
import { extractModelDetailPayload, isModelDetailStillPresent } from '@pages/modeldetail/controllers/page/mappers.ts';
import { getModelDetailPluginStatus } from '@pages/modeldetail/controllers/page/state.ts';
import { applyModelDetailMetricsUpdate } from '@pages/modeldetail/widgets/modelDetailMetrics.ts';

const modelDetailEffectsLogger = createModuleLogger('ModelDetailPage', { defaultLevel: 'warn' });

const handleModelDetailPluginCollectionUpdate = (host: ModelDetailEffectsHost, payload: JsonValue | null): void => {
    const previousPluginStatus = getModelDetailPluginStatus(host.state.model, host.state.pluginCollectionSnapshot);
    const plugins: (JsonValue | null)[] = isArray(payload) ? Array.from(payload) : [];
    host.state.pluginCollectionSnapshot = plugins;
    if (plugins.length > 0) {
        terminateHandledPromise(host.rendering.updateBackendDocumentationLink({ ensurePlugins: false, plugins }));
    }

    if (!host.state.model) {
        host.rendering.populateDetailCards();
        return;
    }
    host.rendering.populateModelInfo();
    host.rendering.updateTestPluginStatusDisplay();
    if (previousPluginStatus !== getModelDetailPluginStatus(host.state.model, plugins)) {
        terminateHandledPromise(refreshModelDetailParameters(host));
    }
};

const handleModelDetailMetricsUpdate = (host: ModelDetailEffectsHost, payload: JsonValue | null): void => {
    applyModelDetailMetricsUpdate(
        {
            unwrapPayload: (raw: JsonValue | null): JsonValue | null => unwrap(raw),
            setCurrentMetrics: (raw): void => {
                host.state.currentMetrics = raw;
            },
            getModel: () => host.state.model,
            setInfo: (id: string, value: JsonValue | null | undefined): void => host.rendering.setInfo(id, value),
            updateTestPluginStatusDisplay: (): void => host.rendering.updateTestPluginStatusDisplay()
        },
        payload
    );
};

const applyCurrentModelDetailMetrics = (host: ModelDetailEffectsHost): void => {
    if (host.state.currentMetrics) {
        handleModelDetailMetricsUpdate(host, host.state.currentMetrics);
    }
};

const handleModelDetailRealtimeModelUpdate = (host: ModelDetailEffectsHost, payload: JsonValue | null): void => {
    const updatedModel = extractModelDetailPayload(host.state.modelId, payload);
    if (updatedModel) {
        if (!host.state.model) {
            return;
        }
        host.state.model = { ...updatedModel };
        host.rendering.persistSnapshots(host.state.model, null);
        host.state.parameterView.setModel(host.state.model);
        host.rendering.populateModelInfo();
        applyCurrentModelDetailMetrics(host);
        terminateHandledPromise(host.rendering.updateBackendDocumentationLink({ ensurePlugins: false }));
        host.rendering.updateTestPluginStatusDisplay();
        host.rendering.populateDetailCards();
        return;
    }

    if (host.state.model && !isModelDetailStillPresent(host.state.modelId, payload)) {
        modelDetailEffectsLogger('warn', 'Model was removed from stream payload');
        host.rendering.onModelDeleted();
    }
};

export { handleModelDetailMetricsUpdate, handleModelDetailPluginCollectionUpdate, handleModelDetailRealtimeModelUpdate };
