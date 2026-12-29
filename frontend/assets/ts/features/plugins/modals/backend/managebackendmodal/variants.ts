/* SoAI - Manage backend modal variant loading [frontend/assets/ts/features/plugins/modals/backend/managebackendmodal/variants.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderManageBackendInfoStatus, renderManageBackendInstallation } from '@features/plugins/modals/backend/managebackendmodal/backendInfo.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import type { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import { loadBackendVariantSelector } from '@features/plugins/modals/backend/backendVariantSelector.ts';
import { hasResolvedBackendInstallation } from '@features/plugins/modals/backend/backendVariantOptions.ts';
import type { BackendManagerDependencies, ManageState } from '@features/plugins/modals/backend/managebackendmodal/types.ts';
import { resetManageBackendButtons, setManageBackendButtonsDisabled, syncManageBackendFooterActions } from '@features/plugins/modals/backend/managebackendmodal/view.ts';

interface ManageBackendVariantLoadDependencies extends BackendManagerDependencies {
    state: ManageState;
    signal: AbortSignal;
    variantLoadToken: SequenceToken;
    canRetryDiscovery(): boolean;
    invalidateComparison(): void;
    flushCatalogRefresh(): void;
}

const renderVariantResolution = (dependencies: ManageBackendVariantLoadDependencies, modalId: string, modalRoot: HTMLElement, plugin: PluginRecord, loaded: boolean): void => {
    dependencies.state.backendVariantsReady = loaded;
    dependencies.host.view.toggleClassName(dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'retry-variants'), modalRoot), dependencies.classNames.hidden, loaded);
    renderManageBackendInfoStatus(dependencies.host.view, dependencies.host.status, dependencies.state.currentPlugin ?? plugin, modalRoot, dependencies.host.status.getStatusManager(), loaded ? 'ready' : 'load-error', dependencies.host.catalog.isFresh());
};

const loadManageBackendVariants = async (dependencies: ManageBackendVariantLoadDependencies, modalId: string, modalRoot: HTMLElement, plugin: PluginRecord, token: number): Promise<void> => {
    dependencies.state.backendVariantsLoading = true;
    const isCurrent = (): boolean => dependencies.variantLoadToken.isActive(token) && dependencies.state.currentPlugin?.name === plugin.name;
    const loadSelector = () =>
        loadBackendVariantSelector({ host: dependencies.host, security: dependencies.security }, modalId, modalRoot, String(plugin.name), {
            disabled: false,
            signal: dependencies.signal,
            onSelectionSettled: dependencies.flushCatalogRefresh,
            onSavingChange: (saving, installationResolved): void => {
                dependencies.state.backendVariantSaving = saving;
                dependencies.state.backendVariantsReady = !saving && installationResolved;
                if (saving) {
                    dependencies.invalidateComparison();
                    dependencies.state.updateInfo = null;
                    dependencies.host.status.setCurrentUpdateInfo(null);
                    resetManageBackendButtons(dependencies, modalId, modalRoot);
                } else {
                    renderVariantResolution(dependencies, modalId, modalRoot, plugin, installationResolved);
                }
                const actionable = syncManageBackendFooterActions(dependencies, modalId, modalRoot, dependencies.state.currentPlugin);
                setManageBackendButtonsDisabled(dependencies, modalId, modalRoot, !dependencies.state.backendVariantsReady || dependencies.state.operationActive || !actionable || !dependencies.host.catalog.isFresh());
            },
            isCurrent
        });
    let payload = await loadSelector();
    if (payload?.installedVariantResolution === 'unavailable' && isCurrent() && dependencies.canRetryDiscovery()) {
        payload = await loadSelector();
    }
    if (!isCurrent()) {
        return;
    }
    dependencies.state.backendVariantsLoading = false;
    const loaded = payload !== null && hasResolvedBackendInstallation(payload);
    dependencies.state.backendVariants = loaded ? payload : null;
    renderManageBackendInstallation(dependencies.host.view, modalRoot, dependencies.host.status.getPluginStatus(dependencies.state.currentPlugin ?? plugin), payload);
    dependencies.state.backendVariantsReady = loaded;
    if (dependencies.state.operationActive) {
        setManageBackendButtonsDisabled({ host: dependencies.host, classNames: dependencies.classNames, state: dependencies.state }, modalId, modalRoot, true);
        return;
    }
    renderVariantResolution(dependencies, modalId, modalRoot, plugin, loaded);
    const footerDependencies = { host: dependencies.host, classNames: dependencies.classNames, state: dependencies.state };
    const hasBackendAction = syncManageBackendFooterActions(footerDependencies, modalId, modalRoot, dependencies.state.currentPlugin);
    setManageBackendButtonsDisabled(footerDependencies, modalId, modalRoot, !loaded || !hasBackendAction || !dependencies.host.catalog.isFresh() || !dependencies.host.catalog.getPlugin(String(plugin.name)));
    dependencies.flushCatalogRefresh();
};

export { loadManageBackendVariants };
