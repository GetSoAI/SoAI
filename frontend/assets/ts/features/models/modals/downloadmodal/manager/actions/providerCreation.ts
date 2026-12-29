/* SoAI - Models feature provider creation [frontend/assets/ts/features/models/modals/downloadmodal/manager/actions/providerCreation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireInputElement, requireSelectElement } from '@core/dom/typedElements.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { createAbortSignalScope, isAbortError } from '@core/errors/abort.ts';
import { isPresentationOwnerCurrent } from '@core/presentationOwner.ts';
import { claimErrorReporting } from '@core/errors/reportingOwnership.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { resolveProviderSetupErrorMessage } from '@core/models/providerSetupErrors.ts';
import { showOperationFailureNotification } from '@core/ui/notifications/operationFailure.ts';
import { i18n } from '@core/i18n/index.ts';
import { createModalElementResolver } from '@core/modals/modalElementResolver.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import type { DownloadModalManagerRuntime } from '@features/models/modals/downloadmodal/manager/contracts.ts';
import { closeDownloadModelModal } from '@features/models/modals/downloadmodal/manager/view.ts';
import { locatePluginByName } from '@features/models/modals/downloadmodal/pluginAvailability.ts';
import { submitProviderForm, validateProviderForm } from '@features/models/providerform/providerSubmission.ts';

const createExternalProvider = async (runtime: DownloadModalManagerRuntime): Promise<void> => {
    if (runtime.state.isCreatingProvider) return;
    const modalId = runtime.modalId;
    const ownership = runtime.host.session.modals.getOwnership(modalId);
    if (ownership === null || ownership.signal.aborted || !runtime.host.session.modals.isOpen(modalId)) return;
    if (!isPresentationOwnerCurrent(runtime.host.owner)) return;
    const modalRoot = runtime.host.session.modals.requireElement(modalId);
    const resolver = createModalElementResolver(modalRoot, 'Download modal');
    const readValue = (token: string): string => requireInputElement(resolver, modalUiSelector(modalId, token), `Download modal ${token}`, modalRoot).value;
    const validation = validateProviderForm(
        {
            pluginName: requireSelectElement(resolver, modalUiSelector(modalId, 'provider-plugin-select'), 'Download modal provider-plugin-select', modalRoot).value,
            name: readValue('provider-name'),
            apiUrl: readValue('provider-api-url'),
            apiKey: readValue('provider-api-key'),
            modelsFilter: readValue('provider-models-filter')
        },
        { getPluginByName: (name) => locatePluginByName(runtime.host, name), isProviderPluginOperational: (plugin) => runtime.host.catalog.isProviderPluginOperational(plugin) }
    );
    if (validation.status === 'invalid') {
        runtime.host.session.showNotification(validation.message, 'error');
        return;
    }
    const name = validation.payload.name;
    const confirmButton = runtime.host.session.requireHTMLElement(modalUiSelector(modalId, 'confirm-download'), modalRoot);
    const disableTargets = [runtime.host.session.requireHTMLElement(modalUiSelector(modalId, 'provider-plugin-select'), modalRoot), runtime.host.session.requireHTMLElement(modalUiSelector(modalId, 'provider-name'), modalRoot), runtime.host.session.requireHTMLElement(modalUiSelector(modalId, 'provider-api-url'), modalRoot), runtime.host.session.requireHTMLElement(modalUiSelector(modalId, 'provider-api-key'), modalRoot), runtime.host.session.requireHTMLElement(modalUiSelector(modalId, 'provider-models-filter'), modalRoot)];
    const discoveryAbort = new AbortController();
    const scope = createAbortSignalScope([discoveryAbort.signal, ownership.signal]);
    const isCurrent = (): boolean => !scope.signal.aborted && runtime.state.providerDiscoveryAbort === discoveryAbort && runtime.host.session.modals.getOwnership(modalId) === ownership && runtime.host.session.modals.isOpen(modalId);
    runtime.state.providerDiscoveryAbort = discoveryAbort;
    runtime.state.isCreatingProvider = true;
    const releaseLoading = (): void => {
        if (runtime.state.providerDiscoveryAbort === discoveryAbort) {
            runtime.state.providerDiscoveryAbort = null;
            runtime.state.isCreatingProvider = false;
            runtime.host.view.setButtonLoading(confirmButton, false, {
                loadingText: i18n.t('models.modal.addProvider.confirmProvider'),
                idleText: i18n.t('models.modal.addProvider.confirmProvider'),
                disableTargets
            });
        }
    };
    scope.signal.addEventListener('abort', releaseLoading, { once: true });
    try {
        runtime.host.view.setButtonLoading(confirmButton, true, {
            loadingText: i18n.t('models.modal.addProvider.confirmProvider'),
            idleText: i18n.t('models.modal.addProvider.confirmProvider'),
            disableTargets
        });
        const outcome = await submitProviderForm({
            pluginName: validation.pluginName,
            payload: validation.payload,
            signal: scope.signal,
            addProvider: (pluginName, payload) => runtime.host.session.api.plugins.providers.add(pluginName, payload),
            waitForModelCatalogChange: (signal) => runtime.host.execution.waitForModelCatalogChange(signal),
            onAccepted: () => {
                if (!isCurrent()) {
                    if (isPresentationOwnerCurrent(runtime.host.owner)) runtime.host.execution.refreshModelsAfterCatalogMutation();
                    return;
                }
                runtime.state.acceptedCatalogMutation = true;
                runtime.host.session.showNotification(i18n.t('models.notifications.providerCreateSuccess', { provider: name }), 'success');
                runtime.host.view.setButtonLoading(confirmButton, true, {
                    loadingText: i18n.t('models.loading.models'),
                    idleText: i18n.t('models.modal.addProvider.confirmProvider'),
                    disableTargets
                });
            }
        });
        if (outcome.status === 'failed') {
            if (!isCurrent() || isAbortError(outcome.error)) return;
            if (outcome.acceptedResponse !== null) {
                runtime.host.session.showNotification(i18n.t('models.errors.providerRefreshFailed'), 'warning');
                return;
            }
            showOperationFailureNotification({ error: outcome.error, notificationMessage: resolveProviderSetupErrorMessage(outcome.error), showNotification: (message, type) => runtime.host.session.showNotification(message, type) });
            return;
        }
        try {
            if (isCurrent()) {
                closeDownloadModelModal(runtime);
            }
        } catch (error) {
            const failure = ensureError(error);
            if (isPresentationOwnerCurrent(runtime.host.owner) && !isAbortError(failure)) {
                if (claimErrorReporting(failure)) errorHandler.warn('DownloadModalController', 'Provider was created but post-accept processing failed', failure);
                runtime.host.session.showNotification(i18n.t('models.errors.providerRefreshFailed'), 'warning');
            }
            return;
        }
        if (!isPresentationOwnerCurrent(runtime.host.owner)) return;
        try {
            await runtime.host.catalog.loadPlugins({ force: true });
            if (isPresentationOwnerCurrent(runtime.host.owner)) runtime.host.catalog.updateProviderButtonVisibility();
        } catch (error) {
            const failure = ensureError(error);
            if (isPresentationOwnerCurrent(runtime.host.owner) && !isAbortError(failure)) {
                if (claimErrorReporting(failure)) errorHandler.warn('DownloadModalController', 'Provider was created but the plugin catalog refresh failed', failure);
                runtime.host.session.showNotification(i18n.t('models.errors.providerRefreshFailed'), 'warning');
            }
        }
    } finally {
        discoveryAbort.abort();
        scope.signal.removeEventListener('abort', releaseLoading);
        scope.cleanup();
    }
};

export { createExternalProvider };
