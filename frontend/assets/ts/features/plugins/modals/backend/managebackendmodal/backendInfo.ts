/* SoAI - Current backend information and badge synchronization [frontend/assets/ts/features/plugins/modals/backend/managebackendmodal/backendInfo.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import type { BackendVariantsResponse } from '@core/api/contracts/pluginManagementContracts.ts';
import { PLUGIN_STATUS_BACKEND_INSTALLING, PLUGIN_STATUS_BACKEND_NOT_INSTALLED, PLUGIN_STATUS_INSTALL_ERROR, PLUGIN_STATUS_UNKNOWN } from '@core/state/pluginStatus.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import { MANAGE_BACKEND_MODAL_ID } from '@features/plugins/modals/backendModals.ts';
import { hasResolvedBackendInstallation, normalizeBackendVariantOptions } from '@features/plugins/modals/backend/backendVariantOptions.ts';
import { renderManageBackendBadge, type ManageBackendBadgeState } from '@features/plugins/modals/backend/managebackendmodal/backendBadge.ts';

interface BackendInfoView {
    optionalHTMLElement(selector: string, context?: Element): HTMLElement | null;
    updateText(target: Element | string, text: string): void;
    updateAttribute(target: Element | string, attribute: string, value: string | null): void;
}

interface BackendInfoStatus {
    getPluginStatus(plugin: PluginRecord): string;
    getBackendStatus(plugin: PluginRecord): string;
    getBackendVersion(plugin: PluginRecord): string;
}

interface BackendInfoIndicator {
    updateIndicator(element: HTMLElement, status: string): void;
}

const isBackendMissing = (pluginStatus: string): boolean => pluginStatus === PLUGIN_STATUS_BACKEND_NOT_INSTALLED || pluginStatus === PLUGIN_STATUS_BACKEND_INSTALLING;

const isBackendInstalled = (pluginStatus: string, payload: BackendVariantsResponse | null): boolean => {
    if (isBackendMissing(pluginStatus)) return false;
    if (payload === null || !hasResolvedBackendInstallation(payload)) return pluginStatus !== PLUGIN_STATUS_INSTALL_ERROR && pluginStatus !== PLUGIN_STATUS_UNKNOWN;
    return normalizeBackendVariantOptions(payload).backendInstalled || Boolean(payload.installedBackendVersion);
};

const renderInstalledDetail = (view: BackendInfoView, modalRoot: HTMLElement, selector: '.plugin-backend-version' | '.plugin-backend-variant', text: string | null): void => {
    const element = view.optionalHTMLElement(selector, modalRoot);
    if (!element) return;
    if (text !== null) view.updateText(element, text);
    view.updateAttribute(element, 'hidden', text === null ? '' : null);
};

const hideInstalledDetails = (view: BackendInfoView, modalRoot: HTMLElement): void => {
    renderInstalledDetail(view, modalRoot, '.plugin-backend-version', null);
    renderInstalledDetail(view, modalRoot, '.plugin-backend-variant', null);
};

const renderManageBackendInfoStatus = (view: BackendInfoView, status: BackendInfoStatus, plugin: PluginRecord, modalRoot: HTMLElement, indicator: BackendInfoIndicator | null, state?: ManageBackendBadgeState, catalogFresh?: boolean): void => {
    const badge = view.optionalHTMLElement('.plugin-install-badge', modalRoot);
    if (!badge) throw new Error('Backend information requires a lifecycle badge');
    const presentation = renderManageBackendBadge(badge, status.getPluginStatus(plugin), state, catalogFresh);
    const led = view.optionalHTMLElement(modalUiSelector(MANAGE_BACKEND_MODAL_ID, 'info-led'), modalRoot);
    if (led) indicator?.updateIndicator(led, presentation.pluginStatus);
    const statusElement = view.optionalHTMLElement('.plugin-info-status', modalRoot);
    if (statusElement) view.updateText(statusElement, i18n.t('plugins.modal.manageBackend.backendStatus', { status: presentation.backendStatus ?? status.getBackendStatus(plugin) }));
    if (isBackendMissing(presentation.pluginStatus)) {
        hideInstalledDetails(view, modalRoot);
        return;
    }
    const version = status.getBackendVersion(plugin);
    if (version) renderManageBackendVersion(view, modalRoot, version);
};

const renderManageBackendVersion = (view: BackendInfoView, modalRoot: HTMLElement, version: string): void => {
    renderInstalledDetail(view, modalRoot, '.plugin-backend-version', i18n.t('plugins.modal.manageBackend.backend_version', { version }));
};

const renderManageBackendInstallation = (view: BackendInfoView, modalRoot: HTMLElement, pluginStatus: string, payload: BackendVariantsResponse | null): void => {
    if (!isBackendInstalled(pluginStatus, payload)) {
        hideInstalledDetails(view, modalRoot);
        return;
    }
    renderManageBackendVersion(view, modalRoot, payload?.installedBackendVersion || i18n.t('common.unknown'));
    renderInstalledDetail(view, modalRoot, '.plugin-backend-variant', payload ? normalizeBackendVariantOptions(payload).installedLabel : null);
};

export { renderManageBackendInfoStatus, renderManageBackendInstallation, renderManageBackendVersion };
