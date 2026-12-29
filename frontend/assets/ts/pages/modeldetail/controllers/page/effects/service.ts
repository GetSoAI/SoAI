/* SoAI - Model detail page control layer effects service [frontend/assets/ts/pages/modeldetail/controllers/page/effects/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { MODELS } from '@core/realtime/streammanager/resources/ids.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError, extractErrorMessage } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { toJsonCompatibleValue } from '@core/primitives/clone.ts';
import { isObject } from '@core/typeGuards.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import type { ModelRecord } from '@core/types/modelTypes.ts';
import { MODEL_STORAGE_PREFIX, PARAMETER_STORAGE_PREFIX, modelDetailLogger, readSnapshot, writeSnapshot } from '@pages/modeldetail/contracts/modelDetailPageSupport.ts';
import type { ModelDetailEffectsDependencies, ModelDetailEffectsHost, ModelDetailParameterAvailabilityPort } from '@pages/modeldetail/controllers/page/effects/types.ts';
import { extractModelDetailPayload } from '@pages/modeldetail/controllers/page/mappers.ts';
import { setModelDetailPageState, updateModelDetailBackendDocumentationLink } from '@pages/modeldetail/controllers/page/view/service.ts';
import { fetchModelSnapshotFromCollection } from '@pages/modeldetail/services/modelDetailSnapshotFetch.ts';
import { handleModelDetailMetricsUpdate, handleModelDetailPluginCollectionUpdate, handleModelDetailRealtimeModelUpdate } from '@pages/modeldetail/controllers/page/effects/events.ts';
import { ensureModelDetailRealtimeCollectionsReady } from '@pages/modeldetail/controllers/page/events.ts';
import { serializeModelParameterPayload } from '@core/api/contracts/modelParameterContracts.ts';
import { invalidateModelDetailParameters, markModelDetailParametersStale, readCachedModelDetailParameters, refreshModelDetailParameters, showCachedModelDetailParameters } from '@pages/modeldetail/controllers/page/effects/parameterSnapshotRuntime.ts';

const composeModelDetailEffects = (host: ModelDetailEffectsDependencies, parameterAvailability: ModelDetailParameterAvailabilityPort): ModelDetailEffectsHost => {
    const updateBackendDocumentationLink = async (options: { ensurePlugins?: boolean; plugins?: (JsonValue | null)[] | null } = {}): Promise<void> => {
        const resolved = await updateModelDetailBackendDocumentationLink(host.view, options);
        host.session.backendDocumentationUrl = resolved.backendDocumentationUrl;
        host.session.pluginSnapshot = resolved.pluginCollectionSnapshot;
        host.updateBackendDocButtonVisibility();
    };

    const effectsHost: ModelDetailEffectsHost = {
        state: {
            pageResources: host.pageResources,
            get isDestroyed(): boolean {
                return host.isDestroyed;
            },
            get signal(): AbortSignal | null {
                return host.pageLifecycle.signal();
            },
            get modelId(): string | null {
                return host.session.modelId;
            },
            get model() {
                return host.session.model;
            },
            set model(value) {
                host.session.model = value;
                host.reconcileOpenAICapabilityState(value);
            },
            get parametersData() {
                return host.session.parameters;
            },
            set parametersData(value) {
                host.session.parameters = value;
            },
            get parameterAuthority() {
                return host.session.parameterAuthority;
            },
            isParameterEditorDirty: (): boolean => host.parameterView.hasParameterChanges(),
            get activeTab(): string {
                return host.session.activeTab;
            },
            get pluginCollectionSnapshot(): (JsonValue | null)[] {
                return host.session.pluginSnapshot;
            },
            set pluginCollectionSnapshot(value: (JsonValue | null)[]) {
                host.session.pluginSnapshot = value;
            },
            get currentMetrics(): JsonObject | null {
                return host.session.metrics;
            },
            set currentMetrics(value: JsonObject | null) {
                host.session.metrics = value;
            },
            streamManager: host.streamManager,
            parameterView: host.parameterView,
            ensureRealtimeCollectionsReady: () =>
                ensureModelDetailRealtimeCollectionsReady(host.session, {
                    signal: effectsHost.state.signal,
                    handleParametersChanged: (universalId) => {
                        if (universalId === host.session.modelId || universalId === host.session.model?.universalId) terminateHandledPromise(invalidateModelDetailParameters(effectsHost));
                    },
                    handleInvalidParametersEvent: () => terminateHandledPromise(invalidateModelDetailParameters(effectsHost)),
                    pageResources: host.pageResources,
                    streaming: host.streaming,
                    handleModelUpdate: (value) => handleModelDetailRealtimeModelUpdate(effectsHost, value),
                    handleMetricsUpdate: (value) => handleModelDetailMetricsUpdate(effectsHost, value),
                    handlePluginCollectionUpdate: (value) => handleModelDetailPluginCollectionUpdate(effectsHost, value),
                    connection: host.streamManager.connection,
                    handleTransportDisconnected: () => markModelDetailParametersStale(effectsHost),
                    handleTransportConnected: (): void => {
                        const status = host.session.parameterAuthority.status;
                        if (status === 'stale' || status === 'unavailable') terminateHandledPromise(refreshModelDetailParameters(effectsHost));
                    },
                    logRealtimeWarning: (message, error) => modelDetailLogger('warn', message, error)
                })
        },
        rendering: {
            runWithBoundary: (name, functionValue) => host.pageLifecycle.run(name, functionValue),
            setLoadError: (error) => host.setLoadError(error),
            setPageState: (state) => setModelDetailPageState(host.view, state),
            applyParametersPayload: (payload) => host.applyParametersPayload(payload),
            mergeParametersPayload: (payload) => host.mergeParametersPayload(payload),
            populateModelInfo: () => host.populateModelInfo(),
            renderParametersInterface: () => host.renderParametersInterface(),
            renderParameterAvailability: () => parameterAvailability.renderParameterAvailability(),
            notifySaveChanged: () => parameterAvailability.notifySaveChanged(),
            notifyParametersUnavailable: (message: string): void => {
                host.feedback.show(message, 'warning');
            },
            persistSnapshots: (modelSnapshot, parameterSnapshot): void => {
                persistModelDetailSnapshots(host.session.modelId, modelSnapshot, parameterSnapshot);
            },
            updateBackendDocumentationLink,
            updateTestPluginStatusDisplay: () => host.updateTestPluginStatusDisplay(),
            populateDetailCards: () => host.populateDetailCards(),
            setInfo: (id, value) => host.setInfo(id, value),
            onModelDeleted: (): void => {
                host.feedback.show(i18n.t('modelDetail.notifications.modelDeleted'), 'info');
                const router = host.router;
                if (!router) {
                    throw new Error('ModelDetailPage requires router for navigation');
                }
                host.pageResources.setTimeout(() => router.navigate('models'), 400);
            }
        }
    };
    return effectsHost;
};
const isModelDetailSnapshotAbortError = (value: Error | JsonValue | null | undefined, isDestroyed: boolean): boolean => {
    return isDestroyed && isAbortError(value);
};
const isModelDetailNotFoundError = (value: Error | JsonValue | null | undefined): boolean => {
    const message = extractErrorMessage(value);
    return Boolean(message && message.includes('not found in collection'));
};
const fetchModelDetailSnapshot = async (host: ModelDetailEffectsHost): Promise<ModelRecord | null> => {
    const modelId = host.state.modelId;
    if (!modelId) throw new Error('ModelDetailPage requires a model identifier');
    return fetchModelSnapshotFromCollection({
        signal: host.state.signal,
        modelId,
        streamManager: host.state.streamManager,
        extractModelPayload: (raw) => extractModelDetailPayload(modelId, raw)
    });
};
const loadModelDetailData = async (host: ModelDetailEffectsHost): Promise<void> => {
    await host.rendering.runWithBoundary('modelDetail:loadModelDetails', async (): Promise<void> => {
        const requestedId = host.state.modelId;
        const signal = host.state.signal;
        try {
            const currentModel = extractModelDetailPayload(host.state.modelId, host.state.streamManager.resources.getResource(MODELS));
            const cachedModel = currentModel ?? (host.state.modelId ? readSnapshot(MODEL_STORAGE_PREFIX, host.state.modelId) : null);
            const cachedParameters = host.state.modelId ? readCachedModelDetailParameters(host.state.modelId) : null;
            if (cachedModel && cachedParameters && isObject(cachedModel)) {
                host.rendering.setLoadError(null);
                host.state.model = cachedModel;
                host.state.parameterView.setModel(host.state.model);
                showCachedModelDetailParameters(host, cachedParameters);
                host.rendering.populateModelInfo();
                host.rendering.setPageState('ready');
                terminateHandledPromise(refreshModelDetailSnapshots(host));
                return;
            }
            await host.state.ensureRealtimeCollectionsReady();
            if (host.state.isDestroyed || host.state.modelId !== requestedId || signal?.aborted || host.state.signal !== signal) return;
            const fetchedModel = await fetchModelDetailSnapshot(host);
            if (host.state.isDestroyed || host.state.modelId !== requestedId || signal?.aborted || host.state.signal !== signal) return;
            const modelSnapshot = extractModelDetailPayload(requestedId, host.state.streamManager.resources.getResource(MODELS)) ?? fetchedModel;
            if (!isObject(modelSnapshot)) {
                throw new Error('Model snapshot is unavailable');
            }
            host.state.model = modelSnapshot;
            errorHandler.info('ModelDetailPage', 'Model snapshot loaded', { id: host.state.modelId });
            host.state.parameterView.setModel(host.state.model);
            await host.rendering.updateBackendDocumentationLink();
            host.rendering.populateModelInfo();
            host.rendering.persistSnapshots(host.state.model, null);
            if (cachedParameters) {
                showCachedModelDetailParameters(host, cachedParameters);
            } else if (host.state.activeTab === 'parameters') {
                host.rendering.renderParametersInterface();
            }
            host.rendering.setLoadError(null);
            host.rendering.setPageState('ready');
            terminateHandledPromise(refreshModelDetailParameters(host));
        } catch (error) {
            const runtimeError = ensureError(error);
            if (!isModelDetailSnapshotAbortError(runtimeError, host.state.isDestroyed)) {
                host.rendering.setLoadError(runtimeError);
                host.rendering.setPageState('error');
                if (!isModelDetailNotFoundError(runtimeError)) {
                    errorHandler.handleError(runtimeError, { context: 'ModelDetailPage.loadModelDetails' });
                }
            }
        }
    });
};
const refreshModelDetailSnapshots = async (host: ModelDetailEffectsHost): Promise<void> => {
    const requestedId = host.state.modelId;
    const signal = host.state.signal;
    try {
        await host.state.ensureRealtimeCollectionsReady();
        if (host.state.isDestroyed || host.state.modelId !== requestedId || signal?.aborted || host.state.signal !== signal) return;
        const fetchedModel = await fetchModelDetailSnapshot(host);
        if (host.state.isDestroyed || host.state.modelId !== requestedId || signal?.aborted || host.state.signal !== signal) return;
        const modelSnapshot = extractModelDetailPayload(requestedId, host.state.streamManager.resources.getResource(MODELS)) ?? fetchedModel;
        if (!isObject(modelSnapshot)) {
            throw new Error('Model snapshot is unavailable');
        }
        host.state.model = modelSnapshot;
        host.state.parameterView.setModel(host.state.model);
        host.rendering.persistSnapshots(modelSnapshot, null);
        host.rendering.populateModelInfo();
    } catch (error) {
        const runtimeError = ensureError(error);
        errorHandler.debug('ModelDetailPage', 'Snapshot refresh failed', runtimeError);
    }
    await refreshModelDetailParameters(host);
};
const persistModelDetailSnapshots = (modelId: string | null, model: ModelDetailEffectsHost['state']['model'], parameters: ModelDetailEffectsHost['state']['parametersData']): void => {
    if (!modelId) {
        return;
    }
    if (model) {
        writeSnapshot(MODEL_STORAGE_PREFIX, modelId, toJsonCompatibleValue(model));
    }
    if (parameters) {
        writeSnapshot(PARAMETER_STORAGE_PREFIX, modelId, serializeModelParameterPayload(parameters));
    }
};

export { composeModelDetailEffects, fetchModelDetailSnapshot, isModelDetailNotFoundError, isModelDetailSnapshotAbortError, loadModelDetailData, persistModelDetailSnapshots, refreshModelDetailSnapshots };
export type { ModelDetailEffectsHost };
