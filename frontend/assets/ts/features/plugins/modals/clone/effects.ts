/* SoAI - Plugins feature clone effects [frontend/assets/ts/features/plugins/modals/clone/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { pluginClonePath } from '@core/api/endpoints/uiPaths.ts';
import { taskProgressPayloadToOperationProgress } from '@core/operationprogress/taskProgressAdapter.ts';
import { APIError } from '@core/apiError.ts';
import { getErrorReference } from '@core/errors/reference.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { isPresentationOwnerActive } from '@core/presentationOwner.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { executeMutationWithClockRecovery } from '@core/mutations/mutationExecution.ts';
import { serializeClonePluginRequest } from '@core/plugins/pluginMutationContracts.ts';
import { settleTrackedTaskStream } from '@core/tasks/trackedTaskStream.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { isPlainObject } from '@core/typeGuards.ts';
import { showOperationFailureNotification } from '@core/ui/notifications/operationFailure.ts';
import { createPluginCloneOperationKey, resolvePluginDisplayName } from '@features/plugins/modals/clone/service.ts';
import type { CloneActionContext, CloneManagerHost } from '@features/plugins/modals/clone/types.ts';

const reportCloneFailure = (host: CloneManagerHost, error: Error): void => {
    if (isAbortError(error) || !isPresentationOwnerActive(host.owner)) return;
    showOperationFailureNotification({
        error,
        operation: i18n.t('plugins.actions.clonePlugin'),
        fallbackMessage: error instanceof APIError && error.code === 'mutation_conflict' ? i18n.t('plugins.errors.cloneConflict') : `${i18n.t('common.errors.unknownError')} · ${i18n.t('app.errors.reference', { reference: getErrorReference(error) })}`,
        showNotification: (message, level): void => host.policy.showNotification(message, level)
    });
};

const executePluginCloneAction = async ({ host, plugin, cloneOptions, modalId, progressReporter }: CloneActionContext): Promise<void> => {
    if (!plugin?.name) {
        throw new Error('CloneManager clone operation requires a plugin name');
    }
    const pluginName = plugin.name;

    const cloneKey = createPluginCloneOperationKey(pluginName);
    const displayName = resolvePluginDisplayName(plugin, host.policy.formatPluginName);
    const cloneMessage = i18n.t('plugins.loading.cloningPlugin');

    try {
        host.execution.setPluginProgressMeta(cloneKey, {
            type: 'plugin-clone',
            pluginName: plugin.name,
            displayName
        });
        progressReporter.update(cloneKey, {
            progress: 0,
            message: cloneMessage,
            state: 'info'
        });

        const handlers = host.execution.createStreamHandlers(cloneKey, cloneMessage, {
            onProgress: (data: JsonValue | null | undefined) => {
                if (progressReporter.hasActiveOperations() && isPlainObject(data)) {
                    progressReporter.update(cloneKey, taskProgressPayloadToOperationProgress(data));
                }
            }
        });

        const accepted = await executeMutationWithClockRecovery(async (taskId) => {
            const requestBody = serializeClonePluginRequest({ ...cloneOptions, taskId });
            const stream = await host.execution.startTaskAction(pluginClonePath(pluginName), {
                method: 'POST',
                body: requestBody,
                handlers,
                operation: {
                    type: 'plugin-clone',
                    pluginName,
                    plugin: pluginName,
                    displayName,
                    message: cloneMessage,
                    cancelable: false,
                    operationKey: cloneKey,
                    requestId: taskId
                }
            });
            if (!stream.accepted) throw new Error('Clone task did not expose accepted task ownership');
            await stream.accepted;
            return stream;
        });
        const settled = await settleTrackedTaskStream({
            tracker: host.execution.streams,
            stream: accepted,
            keyPrefix: cloneKey,
            failMessage: i18n.t('common.errors.unknownError')
        });
        if (settled.cancelled || settled.detached || !isPresentationOwnerActive(host.owner)) return;
        if (!settled.isCompleteEvent) {
            if (settled.message) host.policy.showNotification(settled.message, 'info');
            return;
        }
        host.policy.showNotification(i18n.t('plugins.notifications.cloneSuccess', { plugin: pluginName }), 'success');
        host.view.modals.close(modalId);
    } catch (error) {
        reportCloneFailure(host, ensureError(error));
    } finally {
        host.execution.consumePluginProgressMeta(cloneKey);
        if (progressReporter.hasActiveOperations()) progressReporter.remove(cloneKey);
    }
};

export { executePluginCloneAction, reportCloneFailure };
