/* SoAI - Model test modal effects [frontend/assets/ts/features/modeldetail/modals/testmodalmanager/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { getLogValidation } from '@core/logvalidation/public.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { isArray, isObject } from '@core/typeGuards.ts';
import { resolveModelPluginName } from '@core/models/modelIdentity.ts';
import { runOpenAiModelTestStream } from '@core/openai/modelTestStreamClient.ts';
import type { ModelTestStreamResult } from '@core/openai/modelTestStreamOutcome.ts';
import type { TestModalRuntimeContext } from '@features/modeldetail/modals/testmodalmanager/internalContracts.ts';
import { appendResponseText } from '@features/modeldetail/modals/testmodalmanager/requestDetails.ts';
import { appendLogEntry } from '@features/modeldetail/modals/testmodalmanager/view.ts';
import type { TestModalStreamRequest } from '@features/modeldetail/modals/TestModalManagerTypes.ts';

const MODEL_TEST_LOG_HISTORY_LIMIT = 1;

export const ensureLogStream = (context: TestModalRuntimeContext): void => {
    const model = context.host.model.getModel();
    const pluginName = model ? resolveModelPluginName(model).toLowerCase() : '';
    if (!pluginName || pluginName === 'virtual') {
        return;
    }

    if (context.state.logStreamHandle && context.state.logStreamPluginName !== pluginName) {
        teardownLogStream(context);
    }

    if (context.state.logStreamHandle || context.state.logStreamCallback) {
        return;
    }

    context.state.logStreamPluginName = pluginName;
    context.state.logStreamCallback = (payload: JsonValue | null | undefined): void => {
        if (!payload || !isObject(payload)) {
            return;
        }

        const mode = payload['mode'];
        if (String(mode || '').toLowerCase() === 'history') {
            return;
        }

        const entriesValue = payload['entries'];
        if (!isArray(entriesValue)) {
            return;
        }

        entriesValue.forEach((entry: JsonValue | null | undefined): void => {
            const result = getLogValidation().validateLogEntry(entry);
            const resultObject = isObject(result) ? result : null;
            if (resultObject?.['valid'] && resultObject['entry']) {
                appendLogEntry(context, entry);
            }
        });
    };

    context.state.logStreamHandle = context.host.model.streamLogs(
        pluginName,
        {
            onUpdate: (data: JsonValue | null | undefined): void => {
                try {
                    if (context.state.logStreamCallback) {
                        context.state.logStreamCallback(data);
                    }
                } catch (error) {
                    const runtimeError = ensureError(error);
                    errorHandler.debug('TestModalManager', 'Test log stream handler failed', runtimeError);
                }
            },
            onError: (error: Error | string | null): void => errorHandler.debug('TestModalManager', 'Test log stream encountered error', error)
        },
        {
            historyLimit: MODEL_TEST_LOG_HISTORY_LIMIT
        }
    );
};

export const teardownLogStream = (context: TestModalRuntimeContext): void => {
    if (context.state.logStreamHandle) {
        context.state.logStreamHandle.close();
    }
    context.state.logStreamHandle = null;
    context.state.logStreamCallback = null;
    context.state.logStreamPluginName = null;
};

export const updatePluginStatusDisplay = (context: TestModalRuntimeContext): void => {
    const { host, modalId, modalRoot } = context;
    const status = host.model.getPluginStatus();
    const statusManager = host.workflow.statusManager;
    const pluginColor = status && statusManager ? statusManager.getColor(status) : 'grey';
    const pluginLabel = status ? (statusManager?.getDescription(status) ?? status) : i18n.t('common.unknown');
    const isModelLoaded = host.model.isModelLoaded();
    const modelColor = isModelLoaded ? 'green' : 'grey';
    const modelLabel = isModelLoaded ? i18n.t('modelDetail.modal.test.modelLoaded') : i18n.t('modelDetail.modal.test.modelNotLoaded');

    host.view.updateProperty(host.view.optionalUI(modalUiSelector(modalId, 'plugin-status'), modalRoot), 'className', `ui-status-badge plugin-status-badge ${pluginColor}`);
    host.view.updateProperty(host.view.optionalUI(modalUiSelector(modalId, 'plugin-status-led'), modalRoot), 'className', `status-indicator ${pluginColor}`);
    host.view.updateText(host.view.optionalUI(modalUiSelector(modalId, 'plugin-status-text'), modalRoot), pluginLabel);
    host.view.updateProperty(host.view.optionalUI(modalUiSelector(modalId, 'model-loaded'), modalRoot), 'className', `ui-status-badge plugin-status-badge ${modelColor}`);
    host.view.updateProperty(host.view.optionalUI(modalUiSelector(modalId, 'model-status-led'), modalRoot), 'className', `status-indicator ${modelColor}`);
    host.view.updateText(host.view.optionalUI(modalUiSelector(modalId, 'model-status-text'), modalRoot), modelLabel);
    host.view.toggleClassName(host.view.optionalUI(modalUiSelector(modalId, 'stop-plugin'), modalRoot), 'u-hidden', !host.model.canStopPlugin());

    if (context.state.active && status && statusManager?.isError(status)) {
        context.state.hasPluginError = true;
    }
};

export const runModelTestStream = async (context: TestModalRuntimeContext, request: TestModalStreamRequest, signal: AbortSignal, runSequence: number, getLatestRunSequence: () => number): Promise<ModelTestStreamResult> => {
    const currentRequest = context.state.currentRequest;
    if (!currentRequest) {
        throw new Error('Test stream requires an active request');
    }

    return runOpenAiModelTestStream({
        runId: currentRequest.id,
        request,
        signal,
        cancelReason: 'Model test stream cancelled by the user.',
        isActive: () => runSequence === getLatestRunSequence(),
        errorMessageFallback: i18n.t('modelDetail.modal.test.errorGeneric'),
        onAssistantTextDelta: (delta) => {
            appendResponseText(context, delta);
        }
    });
};
