/* SoAI - Owned backend installation license preparation [frontend/assets/ts/features/plugins/modals/backend/managebackendmodal/installPreparation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { isAbortError, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isLifecycleCancellationError } from '@core/errors/lifecycleCancellation.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { i18n } from '@core/i18n/index.ts';
import { MODAL_HEADER_CLOSE_SELECTOR } from '@core/modals/headerButtons.ts';
import { isPresentationOwnerActive, isPresentationOwnerMutationAllowed } from '@core/presentationOwner.ts';
import { renderLabelAttributes } from '@core/security/labelAttributes.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import { CONFIRMATION_MODAL_ID } from '@core/ui/modals/dialogs/ids.ts';
import { showOperationFailureNotification } from '@core/ui/notifications/operationFailure.ts';
import { requireBackendVariantSelectorValue } from '@features/plugins/modals/backend/backendVariantSelector.ts';
import { startManageBackendInstallOrUpdate, type ManageBackendOperationDependencies } from '@features/plugins/modals/backend/managebackendmodal/backendOperations.ts';
import type { BackendInstallPreparation } from '@features/plugins/modals/backend/managebackendmodal/types.ts';
import { canInstallBackend, setManageBackendButtonsDisabled, syncManageBackendFooterActions } from '@features/plugins/modals/backend/managebackendmodal/view.ts';

const prepareManageBackendInstall = async (dependencies: ManageBackendOperationDependencies, requestedPlugin: PluginRecord): Promise<void> => {
    const { host, state } = dependencies;
    if (state.installPreparation || !requestedPlugin.name) return;
    const plugin = host.catalog.getPlugin(requestedPlugin.name);
    const root = host.view.modals.requireElement(dependencies.modalId);
    const ownership = host.view.modals.getOwnership(dependencies.modalId);
    const eligible = (): boolean => {
        const current = host.catalog.getPlugin(requestedPlugin.name ?? '');
        if (!current) return false;
        const access = host.policy.backendUpdateAccess(current);
        return access.canAdminister && !access.operationActive && isPresentationOwnerActive(host.owner) && isPresentationOwnerMutationAllowed(host.owner) && host.view.modals.isOpen(dependencies.modalId) && host.view.modals.getOwnership(dependencies.modalId) === ownership && ownership !== null && !ownership.signal.aborted && state.backendVariantsReady && !state.backendVariantsLoading && !state.backendVariantSaving && !state.operationActive && canInstallBackend(host.status.getPluginStatus(current)) && host.policy.checkBackendInstallationSupport(current);
    };
    if (!plugin || !host.catalog.isFresh() || !eligible() || !isAvailableFocusTarget(root)) return;
    const preparation: BackendInstallPreparation = {
        controller: new AbortController(),
        pluginName: requestedPlugin.name,
        packageRevision: plugin.logoRevision ?? null,
        variantId: requireBackendVariantSelectorValue(host, dependencies.modalId, root),
        sessionToken: dependencies.operationToken.value,
        phase: 'lookup'
    };
    state.installPreparation = preparation;
    const sameSession = (): boolean => !preparation.controller.signal.aborted && dependencies.operationToken.isActive(preparation.sessionToken) && state.currentPlugin?.name === preparation.pluginName;
    const current = (): boolean => state.installPreparation === preparation && sameSession();
    const targetValid = (): boolean => eligible() && (host.catalog.getPlugin(preparation.pluginName)?.logoRevision ?? null) === preparation.packageRevision && requireBackendVariantSelectorValue(host, dependencies.modalId, root) === preparation.variantId;
    const valid = (): boolean => current() && targetValid();
    const reconcile = (): void => {
        if (current() && !valid()) preparation.controller.abort();
    };
    let unsubscribeCatalog = (): void => {};
    let unsubscribeAccess = (): void => {};
    const render = (): void => {
        if (!host.view.modals.isOpen(dependencies.modalId)) return;
        const actionable = syncManageBackendFooterActions(dependencies, dependencies.modalId, root, host.catalog.getPlugin(preparation.pluginName));
        setManageBackendButtonsDisabled(dependencies, dependencies.modalId, root, !actionable || !host.catalog.isFresh() || !state.backendVariantsReady || state.operationActive || state.backendVariantSaving || state.backendVariantsLoading);
    };
    let install = false;
    try {
        try {
            unsubscribeCatalog = host.catalog.subscribe(reconcile, { emitInitial: false });
            unsubscribeAccess = host.policy.subscribeBackendUpdateAccess(reconcile);
            render();
            await runWithAbortSignalScope([preparation.controller.signal, ownership?.signal], async (signal) => {
                let text: string | null = null;
                try {
                    if (preparation.packageRevision) text = await host.operations.getBackendLicense(preparation.pluginName, preparation.packageRevision, { signal });
                } catch (error) {
                    if (signal.aborted) return;
                    errorHandler.debug('BackendLicense', 'Optional backend license unavailable', ensureError(error));
                }
                if (!valid() || signal.aborted || !isAvailableFocusTarget(root) || host.view.modals.getOwnership(CONFIRMATION_MODAL_ID) !== null) return;
                if (text) {
                    preparation.phase = 'confirmation';
                    render();
                    const close = host.view.requireHTMLElement(MODAL_HEADER_CLOSE_SELECTOR, root);
                    if (isAvailableFocusTarget(close)) close.focus({ preventScroll: true });
                    const title = i18n.t('plugins.modal.backendLicense.title', { plugin: plugin.displayName || host.operations.formatPluginName(preparation.pluginName) });
                    const accepted = await requireDialogsService().showConfirmation({
                        owner: host.owner,
                        signal,
                        title,
                        message: '',
                        icon: false,
                        description: uiHtml`<pre class="system-info-content u-stretch" tabindex="0" dir="auto"${renderLabelAttributes(title)}>${text}</pre>`.html,
                        descriptionAllowHTML: true,
                        cancelText: i18n.t('common.cancel'),
                        confirmText: i18n.t('plugins.modal.backendLicense.acceptAndInstall'),
                        variant: 'backend-license',
                        confirmVariant: 'ui-variant-success'
                    });
                    if (!accepted) return;
                }
                if (!signal.aborted && !host.catalog.isFresh()) await host.catalog.refresh();
                install = !signal.aborted && valid();
            });
        } finally {
            const failures: Error[] = [];
            runCleanupStepCollectingFailure(unsubscribeCatalog, failures);
            runCleanupStepCollectingFailure(unsubscribeAccess, failures);
            if (state.installPreparation === preparation) {
                state.installPreparation = null;
                if (!install && dependencies.operationToken.isActive(preparation.sessionToken)) {
                    runCleanupStepCollectingFailure(render, failures);
                    runCleanupStepCollectingFailure(dependencies.flushCatalogRefresh, failures);
                }
            }
            throwCollectedCleanupFailures(failures);
        }
        if (install && state.installPreparation === null && sameSession() && targetValid()) await startManageBackendInstallOrUpdate(dependencies, host.catalog.getPlugin(preparation.pluginName) ?? plugin, 'install');
    } catch (error) {
        if (isAbortError(error) || isLifecycleCancellationError(error)) return;
        const failure = ensureError(error);
        errorHandler.error('BackendLicense', 'Backend installation preparation failed', failure);
        if (isPresentationOwnerActive(host.owner) && state.currentPlugin?.name === preparation.pluginName && host.view.modals.getOwnership(dependencies.modalId) === ownership) {
            showOperationFailureNotification({ error: failure, fallbackMessage: i18n.t('plugins.notifications.backendInstallFailed'), showNotification: host.operations.showNotification });
        }
    }
};

export { prepareManageBackendInstall };
