/* SoAI - Plugins feature manage backend modal rendering [frontend/assets/ts/features/plugins/modals/backend/managebackendmodal/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { updateCallout } from '@core/ui/callout.ts';
import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';
import { canCheckPluginBackend, canUpdatePluginBackend } from '@core/plugins/backendUpdates.ts';
import { toTrustedUiHtml } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { modalUiId, modalUiSelector } from '@core/modals/uiIds.ts';
import { getPluginSystemRequirementMessages } from '@core/plugins/systemRequirements.ts';
import { PLUGIN_STATUS_BACKEND_INSTALLING, PLUGIN_STATUS_BACKEND_NOT_INSTALLED, PLUGIN_STATUS_BACKEND_UPDATING, PLUGIN_STATUS_INSTALL_ERROR, PLUGIN_STATUS_REMOVING_BACKEND } from '@core/state/pluginStatus.ts';
import type { PluginBackendUpdateStatus } from '@core/api/contracts/pluginManagementContracts.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import { setElementDisabledState } from '@features/plugins/contracts/pluginPageSupport.ts';
import type { BackendManagerSecurity } from '@features/plugins/modals/backend/backendTypes.ts';
import { buildBackendWebsiteLink, getBackendWebsiteUrl } from '@features/plugins/modals/backend/backendWebsiteLink.ts';
import { setBackendVariantSelectorDisabled } from '@features/plugins/modals/backend/backendVariantSelector.ts';
import { renderManageBackendInfoStatus, renderManageBackendVersion } from '@features/plugins/modals/backend/managebackendmodal/backendInfo.ts';
import type { ManageBackendManagerHost, ManageClassNames, ManageState } from '@features/plugins/modals/backend/managebackendmodal/types.ts';

interface ManageInfoViewDependencies {
    classNames: ManageClassNames;
    host: ManageBackendManagerHost;
    security: BackendManagerSecurity;
}

interface ManageButtonsViewDependencies {
    host: ManageBackendManagerHost;
    classNames: ManageClassNames;
}

interface ManageUpdateViewDependencies extends ManageButtonsViewDependencies {
    host: ManageBackendManagerHost;
    state: ManageState;
    security: BackendManagerSecurity;
}

const renderManageBackendInfo = (dependencies: ManageInfoViewDependencies, modalId: string, modalRoot: HTMLElement, plugin: PluginRecord, loadingVariants: boolean): void => {
    dependencies.host.view.addClassName(dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'retry-variants'), modalRoot), dependencies.classNames.hidden);
    const info = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'plugin-info'), modalRoot);
    const unknown = i18n.t('common.unknown');
    const name = String(plugin.displayName ?? '').trim() || dependencies.host.operations.formatPluginName(String(plugin.name)) || unknown;

    const pluginVersion = i18n.t('plugins.modal.manageBackend.pluginVersion', { version: String(plugin.versionSoaiplugin ?? '').trim() || i18n.t('common.notAvailableShort') });
    const author = i18n.t('plugins.modal.manageBackend.author', { author: String(plugin.authorSoaiplugin ?? '').trim() || unknown });
    const websiteUrl = getBackendWebsiteUrl(plugin);
    const pluginDetails = JSON.stringify([name, pluginVersion, author, websiteUrl]);

    if (info.firstElementChild === null || dependencies.host.view.dom.getData(info, 'pluginDetails') !== pluginDetails) {
        const esc = (value: string): string => dependencies.security.escapeHtml(value);
        const infoMarkup = toTrustedUiHtml(`
        <div class="plugin-info-item">
        <div class="plugin-info-content">
        <div class="plugin-info-name">
        <span id="${modalUiId(modalId, 'info-led')}" class="status-indicator plugin-info-led"></span>
        <span data-tooltip="${esc(name)}">${esc(name)} ${i18n.t('plugins.modal.manageBackend.pluginSuffix')}</span>
        </div>
        <div class="plugin-info-details plugin-info-version plugin-backend-version" data-presence data-presence-atomic hidden></div>
        <div class="plugin-info-details"><span class="plugin-info-version">${esc(pluginVersion)}</span><span class="plugin-info-author">${esc(author)}</span></div>
        <div class="plugin-info-details"><span class="plugin-info-status"></span></div>
        <div class="plugin-info-details plugin-backend-variant" data-presence data-presence-atomic hidden></div>
        ${buildBackendWebsiteLink(modalUiId(modalId, 'website-link'), websiteUrl, dependencies.security)}
        </div>
        <div class="plugin-install-badge inline-loading-status u-hidden" role="status" aria-live="polite"></div>
        </div>`);
        dependencies.host.view.updateHTML(info, infoMarkup, { escape: false });
        dependencies.host.view.setDataAttribute(info, 'pluginDetails', pluginDetails);
    }
    renderManageBackendInfoStatus(dependencies.host.view, dependencies.host.status, plugin, modalRoot, dependencies.host.status.getStatusManager(), loadingVariants ? 'loading' : 'ready', dependencies.host.catalog.isFresh());
};

const renderManageBackendWarning = (dependencies: ManageInfoViewDependencies & { classNames: ManageClassNames }, modalId: string, modalRoot: HTMLElement, plugin: PluginRecord): void => {
    const warning = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'warning'), modalRoot);
    const messages = getPluginSystemRequirementMessages(plugin, 'install_backend');
    updateCallout(warning, messages.length > 0, () => {
        dependencies.host.view.toggleClassName(warning, dependencies.classNames.hidden, messages.length === 0);
        if (!messages.length) {
            warning.replaceChildren();
            return;
        }
        const markup = toTrustedUiHtml(messages.map((message) => `<span>${dependencies.security.escapeHtml(message)}</span>`).join('<br>'));
        dependencies.host.view.updateHTML(warning, markup, { escape: false });
    });
};

const resetManageBackendButtons = (dependencies: ManageButtonsViewDependencies, modalId: string, modalRoot: HTMLElement): void => {
    const checkBtn = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'check-update'), modalRoot);
    dependencies.host.view.updateText(checkBtn, i18n.t('plugins.modal.manageBackend.checkUpdates'));
    checkBtn.className = 'ui-button ui-variant-primary backend-check-button';
    setElementDisabledState(dependencies.host.view, checkBtn, false, dependencies.classNames.disabled);
    dependencies.host.view.setDataAttribute(checkBtn, 'mode', 'check');

    const uninstallBtn = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'uninstall'), modalRoot);
    setElementDisabledState(dependencies.host.view, uninstallBtn, false, dependencies.classNames.disabled);
    const startBtn = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'start-install'), modalRoot);
    setElementDisabledState(dependencies.host.view, startBtn, false, dependencies.classNames.disabled);

    const versionInfo = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'version-info'), modalRoot);
    dependencies.host.view.addClassName(versionInfo, dependencies.classNames.hidden);
    versionInfo.replaceChildren();
};

const canInstallBackend = (status: string | null): boolean => status === PLUGIN_STATUS_BACKEND_NOT_INSTALLED || status === PLUGIN_STATUS_INSTALL_ERROR;

const syncManageBackendFooterActions = (dependencies: ManageButtonsViewDependencies & { state: Pick<ManageState, 'backendVariants'> }, modalId: string, modalRoot: HTMLElement, plugin: PluginRecord | null): boolean => {
    const status = plugin ? dependencies.host.status.getPluginStatus(plugin) : null;
    const canInstall = canInstallBackend(status);
    const canManage = status !== null && !canInstall && status !== PLUGIN_STATUS_BACKEND_INSTALLING && status !== PLUGIN_STATUS_BACKEND_UPDATING && status !== PLUGIN_STATUS_REMOVING_BACKEND;
    const manageHidden = !canManage;
    const retained = status === PLUGIN_STATUS_BACKEND_NOT_INSTALLED && dependencies.state.backendVariants?.backendCleanupAvailable === true;
    const removalHidden = manageHidden && status !== PLUGIN_STATUS_INSTALL_ERROR && !retained;
    const installHidden = !canInstall;
    const uninstallBtn = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'uninstall'), modalRoot);
    const checkBtn = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'check-update'), modalRoot);
    const startBtn = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'start-install'), modalRoot);
    dependencies.host.view.toggleClassName(uninstallBtn, dependencies.classNames.hidden, removalHidden);
    dependencies.host.view.toggleClassName(checkBtn, dependencies.classNames.hidden, manageHidden);
    dependencies.host.view.toggleClassName(startBtn, dependencies.classNames.hidden, installHidden);
    setElementDisabledState(dependencies.host.view, uninstallBtn, removalHidden, dependencies.classNames.disabled);
    setElementDisabledState(dependencies.host.view, checkBtn, manageHidden, dependencies.classNames.disabled);
    setElementDisabledState(dependencies.host.view, startBtn, installHidden, dependencies.classNames.disabled);
    const selectorSlot = dependencies.host.view.optionalHTMLElement(modalUiSelector(modalId, 'variant-selector'), modalRoot);
    if (selectorSlot) {
        dependencies.host.view.toggleClassName(selectorSlot, dependencies.classNames.hidden, !canManage && !canInstall);
    }
    return canManage || canInstall;
};

const renderManageBackendUpdateInfo = (dependencies: ManageUpdateViewDependencies, modalId: string, modalRoot: HTMLElement, info: PluginBackendUpdateStatus | null, updateAvailable: boolean): void => {
    const versionInfo = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'version-info'), modalRoot);
    const currentPlugin = dependencies.state.currentPlugin;
    if (!currentPlugin) {
        throw new Error('Manage backend update info requires an active plugin');
    }

    const versionToNormalize = info?.currentVersion ?? dependencies.state.backendVariants?.installedBackendVersion ?? currentPlugin.backendVersion;
    const current = dependencies.host.status.normalizeVersion(versionToNormalize);

    if (info?.currentVersion) renderManageBackendVersion(dependencies.host.view, modalRoot, info.currentVersion);

    if (updateAvailable) {
        const latest = dependencies.host.status.normalizeVersion(info?.latestVersion);
        const updateMarkup = toTrustedUiHtml(`<div class="form-group"><label>${i18n.t('plugins.modal.manageBackend.update_available')}</label>
                <div class="version-comparison">
                <div class="version-item"><span class="version-label">${i18n.t('plugins.modal.manageBackend.current_version')}</span><span class="version-value">${dependencies.security.escapeHtml(current.raw ?? i18n.t('common.unknown'))}</span></div>
                <div class="version-arrow">→</div>
                <div class="version-item"><span class="version-label">${i18n.t('plugins.modal.manageBackend.newVersion')}</span><span class="version-value version-new">${dependencies.security.escapeHtml(latest.raw ?? i18n.t('common.unknown'))}</span></div>
                </div></div>`);
        dependencies.host.view.updateHTML(versionInfo, updateMarkup, { escape: false });
    } else {
        const currentVersionMarkup = toTrustedUiHtml(`<div class="form-group"><label>${i18n.t('plugins.modal.manageBackend.upToDate')}</label>
                <div class="version-comparison">
                <div class="version-item"><span class="version-label">${i18n.t('plugins.modal.manageBackend.currentVersionLabel')}</span><span class="version-value">${dependencies.security.escapeHtml(current.raw ?? i18n.t('common.unknown'))}</span></div>
                </div></div>`);
        dependencies.host.view.updateHTML(versionInfo, currentVersionMarkup, { escape: false });
    }

    dependencies.host.view.removeClassName(versionInfo, dependencies.classNames.hidden);
};

const showManageBackendUpdateAvailable = (dependencies: ManageUpdateViewDependencies, modalId: string, modalRoot: HTMLElement, info: PluginBackendUpdateStatus): void => {
    renderManageBackendUpdateInfo(dependencies, modalId, modalRoot, info, true);
    const checkBtn = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'check-update'), modalRoot);
    dependencies.host.view.updateText(checkBtn, i18n.t('plugins.modal.manageBackend.update'));
    checkBtn.className = 'ui-button ui-variant-primary backend-check-button';
    dependencies.host.view.setDataAttribute(checkBtn, 'mode', 'update');
    setManageBackendButtonsDisabled(dependencies, modalId, modalRoot, !dependencies.state.backendVariantsReady || dependencies.state.operationActive);
};

const showManageBackendNoUpdateAvailable = (dependencies: ManageUpdateViewDependencies, modalId: string, modalRoot: HTMLElement): void => {
    renderManageBackendUpdateInfo(dependencies, modalId, modalRoot, dependencies.state.updateInfo, false);
};

const hideManageBackendUpdateControls = (dependencies: ManageButtonsViewDependencies, modalId: string, modalRoot: HTMLElement): void => {
    const checkBtn = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'check-update'), modalRoot);
    dependencies.host.view.addClassName(checkBtn, dependencies.classNames.hidden);
    setElementDisabledState(dependencies.host.view, checkBtn, true, dependencies.classNames.disabled);
    const selectorSlot = dependencies.host.view.optionalHTMLElement(modalUiSelector(modalId, 'variant-selector'), modalRoot);
    if (selectorSlot) {
        dependencies.host.view.addClassName(selectorSlot, dependencies.classNames.hidden);
    }
    const versionInfo = dependencies.host.view.optionalHTMLElement(modalUiSelector(modalId, 'version-info'), modalRoot);
    if (versionInfo) {
        dependencies.host.view.addClassName(versionInfo, dependencies.classNames.hidden);
        versionInfo.replaceChildren();
    }
};

const setManageBackendButtonsDisabled = (dependencies: ManageButtonsViewDependencies & { state: ManageState }, modalId: string, modalRoot: HTMLElement, disabled: boolean): void => {
    const preparation = dependencies.state.installPreparation;
    disabled = disabled || preparation !== null;
    const checkBtn = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'check-update'), modalRoot);
    const uninstallBtn = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'uninstall'), modalRoot);
    const startBtn = dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'start-install'), modalRoot);
    const plugin = dependencies.host.catalog.getPlugin(dependencies.host.view.dom.getData(modalRoot, 'pluginName') ?? '');
    const access = plugin ? dependencies.host.policy.backendUpdateAccess(plugin) : null;
    const updateMode = dependencies.host.view.dom.getData(checkBtn, 'mode') === 'update';
    const checkAllowed = plugin && access && (updateMode ? canUpdatePluginBackend(plugin, access) : canCheckPluginBackend(access));
    setElementDisabledState(dependencies.host.view, dependencies.host.view.requireHTMLElement(modalUiSelector(modalId, 'retry-variants'), modalRoot), preparation !== null || !access || !canCheckPluginBackend(access) || dependencies.host.view.optionalHTMLElement('.plugin-install-badge', modalRoot)?.hasAttribute('data-local-backend-operation') === true, dependencies.classNames.disabled);
    setElementDisabledState(dependencies.host.view, checkBtn, disabled || !checkAllowed, dependencies.classNames.disabled);
    setElementDisabledState(dependencies.host.view, uninstallBtn, disabled, dependencies.classNames.disabled);
    setElementDisabledState(dependencies.host.view, startBtn, disabled, dependencies.classNames.disabled);
    setAriaBusy(startBtn, preparation?.phase === 'lookup');
    setBackendVariantSelectorDisabled(dependencies.host, modalId, modalRoot, disabled);
};

const clearManageBackendModalView = (dependencies: ManageButtonsViewDependencies, modalId: string, modalRoot: HTMLElement): void => {
    const infoContainer = dependencies.host.view.optionalHTMLElement(modalUiSelector(modalId, 'plugin-info'), modalRoot);
    if (infoContainer) {
        infoContainer.replaceChildren();
    }
    const versionInfo = dependencies.host.view.optionalHTMLElement(modalUiSelector(modalId, 'version-info'), modalRoot);
    if (versionInfo) {
        dependencies.host.view.addClassName(versionInfo, dependencies.classNames.hidden);
        versionInfo.replaceChildren();
    }
    const warning = dependencies.host.view.optionalHTMLElement(modalUiSelector(modalId, 'warning'), modalRoot);
    if (warning) {
        dependencies.host.view.addClassName(warning, dependencies.classNames.hidden);
        warning.replaceChildren();
    }
    const operationContainer = dependencies.host.view.optionalHTMLElement(modalUiSelector(modalId, 'operation-container'), modalRoot);
    if (operationContainer) {
        operationContainer.replaceChildren();
    }
};

export { canInstallBackend, clearManageBackendModalView, hideManageBackendUpdateControls, renderManageBackendInfo, renderManageBackendWarning, resetManageBackendButtons, setManageBackendButtonsDisabled, showManageBackendNoUpdateAvailable, showManageBackendUpdateAvailable, syncManageBackendFooterActions };
