/* SoAI - Plugins feature clone rendering [frontend/assets/ts/features/plugins/modals/clone/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ClonePort } from '@core/api/contracts/pluginManagementContracts.ts';
import { joinUiHtml, uiHtml } from '@core/security/uiHtml.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { modalUiId } from '@core/modals/uiIds.ts';
import { toTrimmedString } from '@core/normalize.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import type { CloneManagerHost, SecurityService } from '@features/plugins/modals/clone/types.ts';

const renderClonePorts = (modalId: string, ports: readonly ClonePort[]): TrustedHtml =>
    joinUiHtml(
        ports.map(
            (port, index) => uiHtml`
    <label class="plugin-clone-item">
        <span class="plugin-clone-item-title">${i18n.t('plugins.modal.clonePlugin.port')}${ports.length > 1 ? ` (${port.name})` : ''}</span>
        <input id="${modalUiId(modalId, `port-${index}`)}" class="form-input" type="number" dir="ltr" inputmode="numeric" min="1" max="65535" step="1" required value="${port.suggested}">
    </label>
`
        )
    );

interface ClonePluginInfoMarkupOptions {
    modalId: string;
    plugin: PluginRecord;
    host: CloneManagerHost;
    security: SecurityService;
    pluginStatus: string;
    displayName: string;
}

const renderClonePluginInfoMarkup = ({ modalId, plugin, host, security, pluginStatus, displayName }: ClonePluginInfoMarkupOptions): TrustedHtml => {
    const statusText = host.policy.statusManager.getDescription(pluginStatus);
    const statusHtml = i18n.t('plugins.modal.clonePlugin.status', {
        status: host.policy.sanitizeText(statusText)
    });
    const versionValue = toTrimmedString(plugin.versionSoaiplugin);
    const versionHtml = i18n.t('plugins.modal.clonePlugin.version', {
        version: security.escapeHtml(versionValue ? versionValue : i18n.t('common.notAvailableShort'))
    });
    const authorValue = toTrimmedString(plugin.authorSoaiplugin);
    const authorHtml = i18n.t('plugins.modal.clonePlugin.author', {
        author: security.escapeHtml(authorValue ? authorValue : i18n.t('common.unknown'))
    });
    const cloneModelsLabel = security.escapeHtml(i18n.t('plugins.modal.clonePlugin.cloneModels'));
    const cloneModelsDescription = security.escapeHtml(i18n.t('plugins.modal.clonePlugin.cloneModelsDesc'));
    const customNameLabel = security.escapeHtml(i18n.t('plugins.modal.clonePlugin.customName'));
    const customNameDescription = security.escapeHtml(i18n.t('plugins.modal.clonePlugin.customNameDesc'));

    return toTrustedUiHtml(`
                    <div class="plugin-info-item plugin-clone-summary">
                        <div class="plugin-info-content">
                            <div class="plugin-info-name">
                                <span id="${modalUiId(modalId, 'info-led')}" class="status-indicator plugin-info-led"></span>
                                <span data-tooltip="${security.escapeHtml(displayName)}">${security.escapeHtml(displayName)}</span>
                            </div>
                            <div class="plugin-info-details">
                                <span class="plugin-info-version">${versionHtml}</span>
                                <span class="plugin-info-author">${authorHtml}</span>
                            </div>
                            <div class="plugin-info-details">
                                <span class="plugin-info-status">${statusHtml}</span>
                            </div>
                        </div>
                        <div class="plugin-clone-controls" data-presence-morph>
                            <div class="plugin-clone-item">
                                <div class="plugin-clone-item-label">
                                    <span class="plugin-clone-item-title">${security.escapeHtml(i18n.t('plugins.modal.clonePlugin.title'))}</span>
                                </div>
                                <label class="toggle-switch">
                                    <input type="checkbox" id="${modalUiId(modalId, 'plugin-toggle')}" aria-label="${security.escapeHtml(i18n.t('plugins.modal.clonePlugin.title'))}">
                                    <span class="slider"></span>
                                </label>
                            </div>
                            <div id="${modalUiId(modalId, 'ports')}" class="plugin-clone-ports" data-presence data-presence-atomic hidden></div>
                            <div class="plugin-clone-item">
                                <div class="plugin-clone-item-label">
                                    <span class="plugin-clone-item-title">${cloneModelsLabel}</span>
                                    <span class="plugin-clone-item-description">${cloneModelsDescription}</span>
                                </div>
                                <label class="toggle-switch">
                                    <input type="checkbox" id="${modalUiId(modalId, 'models-toggle')}" aria-label="${cloneModelsLabel}">
                                    <span class="slider"></span>
                                </label>
                            </div>
                            <div class="plugin-clone-item">
                                <div class="plugin-clone-item-label">
                                    <span class="plugin-clone-item-title">${customNameLabel}</span>
                                    <span class="plugin-clone-item-description">${customNameDescription}</span>
                                </div>
                                <label class="toggle-switch">
                                    <input type="checkbox" id="${modalUiId(modalId, 'custom-name-toggle')}" aria-label="${customNameLabel}">
                                    <span class="slider"></span>
                                </label>
                            </div>
                            <div id="${modalUiId(modalId, 'name-input-container')}" class="plugin-clone-name-input" data-presence data-presence-atomic hidden>
                                <input type="text" id="${modalUiId(modalId, 'name-input')}" class="form-input" aria-label="${customNameLabel}" placeholder="${security.escapeHtml(i18n.t('plugins.modal.clonePlugin.namePlaceholder'))}">
                            </div>
                        </div>
                    </div>`);
};

export { renderClonePluginInfoMarkup, renderClonePorts };
